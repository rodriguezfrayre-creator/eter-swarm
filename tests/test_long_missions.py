"""Sustained load regressions without a provider, a GPU or user data."""
import asyncio
import json
import sqlite3
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import db
import opencode_ops
import server


def test_snapshot_reuses_one_connection_and_closes_it_on_error(monkeypatch):
    opened = []
    connect = sqlite3.connect

    def track(path, **kwargs):
        con = connect(path, **kwargs)
        if str(path) == str(db.DB_PATH):
            opened.append(con)
        return con

    monkeypatch.setattr(sqlite3, "connect", track)
    hub = server.hub
    assert hub.snapshot()["projects"]
    assert len(opened) == 1
    with monkeypatch.context() as m:
        m.setattr(db, "list_library_docs", Mock(side_effect=RuntimeError("simulated")))
        with pytest.raises(RuntimeError):
            hub.snapshot()
    assert hub.snapshot()["projects"]
    assert len(opened) == 3
    for con in opened:
        with pytest.raises(sqlite3.ProgrammingError):
            con.execute("SELECT 1")


def test_stream_tail_preserves_text_while_running():
    rt = server.SlotRuntime(slot_id=5, status="running")
    parts = [f"línea {n} 🌸\n" for n in range(600)]
    for part in parts:
        rt.record_event({"kind": "assistant", "text": part})
        rt.record_event({"kind": "tool", "text": "x" * 20000})
    state = rt.to_public()
    assert len(rt.events) == len(state["events"]) == 120
    assert len(state["events"][-1]["text"]) <= 4096
    tail = "".join(e["text"] for e in state["events"] if e["kind"] == "assistant")
    assert state["stream_prefix"] + tail == "".join(parts)
    rt.status = "done"
    assert not rt.to_public().get("stream_prefix")


@pytest.mark.parametrize("error_stream", ["stdout", "stderr"])
def test_early_quota_error_survives_log_rotation(error_stream, monkeypatch, tmp_path):
    async def simulate():
        hub = server.SwarmHub()
        rt = hub.runtimes[4]
        rt.run_id, rt.status, rt.cwd = "sample", "running", str(tmp_path)
        streams = {k: asyncio.StreamReader() for k in ("stdout", "stderr")}
        streams[error_stream].feed_data(b'{"type":"error","message":"rate limit"}\n')
        streams["stderr"].feed_data(b"noise\n" * 500)
        streams["stdout"].feed_data(b'{"item":{"type":"agent_message","text":"ok"}}\n')
        streams["stdout"].feed_data(b'{"type":"turn.completed","usage":{"output_tokens":19}}\n')
        for stream in streams.values():
            stream.feed_eof()
        proc = SimpleNamespace(stdin=None, wait=AsyncMock(return_value=1), **streams)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=proc))
        monkeypatch.setattr(db, "save_run", Mock())
        monkeypatch.setattr(server, "RUNS_DIR", tmp_path)
        await hub._run_codex(rt, hub.get_slot_cfg(4), "test", tmp_path,
                             "test", "medium", "read-only", [], None, False)
        assert rt.in_cooldown() and rt.last_message == "ok"
        assert rt.usage["output_tokens"] == 19
        assert len(rt.events) == 120
        assert rt.to_public()["events"][-1]["text"] == "noise"
    asyncio.run(simulate())


def test_opencode_usage_skips_foreign_and_broken_rows_across_batches(tmp_path):
    path = tmp_path / "usage.sqlite"
    now = int(time.time() * 1000)
    message = json.dumps({"model": {"providerID": "opencode-go", "id": "demo"},
                          "tokens": {"input": 9, "output": 2}, "cost": 0.01})
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE session_message(type TEXT, time_created INTEGER, data TEXT)")
        rows = [("assistant", now, message)] * 512 + [
            ("assistant", now, "opencode-go broken"),
            ("user", now, message),
            ("assistant", now, message.replace("opencode-go", "other")),
            ("assistant", 1, message),
        ]
        con.executemany("INSERT INTO session_message VALUES (?,?,?)", rows)
    totals = opencode_ops.read_opencode_go_usage(db_path=path)["totals"]
    assert totals["tokens_all"] == 513 * 11
    assert totals["cost_5h"] == totals["cost_30d"] == 5.12
    assert totals["cost_all"] == 5.13


def test_slow_websocket_does_not_block_stream_or_reorder_events(monkeypatch):
    class Client:
        def __init__(self, blocked=False):
            self.blocked = blocked
            self.ready = asyncio.Event()
            self.disconnect = asyncio.Event()
            self.sent = []
            self.close_code = None

        async def accept(self):
            pass

        async def send_text(self, text):
            packet = json.loads(text)
            if not self.ready.is_set():
                assert packet["type"] == "state"
                self.ready.set()
                return
            if self.blocked:
                await release.wait()
            self.sent.append(packet["index"])

        async def receive_text(self):
            await self.disconnect.wait()
            raise server.WebSocketDisconnect()

        async def close(self, code):
            self.close_code = code
            self.disconnect.set()

    release = asyncio.Event()

    async def exercise():
        hub = server.SwarmHub()
        monkeypatch.setattr(server, "hub", hub)
        slow, fast = Client(True), Client()
        tasks = [asyncio.create_task(server.websocket_endpoint(c)) for c in (slow, fast)]
        try:
            await asyncio.gather(slow.ready.wait(), fast.ready.wait())
            for index in range(300):
                await hub.broadcast({"type": "slot_event", "index": index})
            while len(fast.sent) < 300:
                await asyncio.sleep(0)
            assert fast.sent == list(range(300))
            release.set()
            await tasks[0]
            assert slow.close_code == 1013
        finally:
            for c in (slow, fast):
                c.disconnect.set()
            await asyncio.gather(*tasks)
        assert not hub.clients

    asyncio.run(asyncio.wait_for(exercise(), timeout=3))


def test_stale_usage_refresh_is_shared_and_off_the_event_loop(monkeypatch):
    import threading

    async def exercise():
        hub = server.SwarmHub()
        budget = float(hub.config.get("opencode_go_monthly_usd") or 60)
        old = opencode_ops.read_opencode_go_usage(monthly_budget_usd=budget)
        refreshed = {**old, "changed": True}
        loop_thread = threading.get_ident()
        calls = []

        def read(**kwargs):
            calls.append(threading.get_ident())
            monkeypatch.setattr(opencode_ops, "_USAGE_CACHE",
                                (opencode_ops._usage_mtime(opencode_ops.OPENCODE_DB),
                                 budget, time.time(), refreshed))
            return refreshed

        monkeypatch.setattr(opencode_ops, "_USAGE_CACHE", (0, budget, 0, old))
        monkeypatch.setattr(opencode_ops, "read_opencode_go_usage", read)
        for _ in range(4):
            assert hub.snapshot()["opencode_usage"] is old
        await hub._usage_refresh
        assert len(calls) == 1 and calls[0] != loop_thread
        assert hub.snapshot()["opencode_usage"] is refreshed
        assert opencode_ops.cached_usage(budget + 1) == (None, True)

    asyncio.run(exercise())


def test_startup_warms_usage_before_first_request(monkeypatch):
    import threading

    async def run():
        hub = server.SwarmHub()
        monkeypatch.setattr(server, "hub", hub)
        monkeypatch.setattr(hub, "refresh_auth", AsyncMock())
        monkeypatch.setattr(opencode_ops, "_USAGE_CACHE", None)
        read = opencode_ops.read_opencode_go_usage
        calls = []

        def tracked(**kwargs):
            calls.append(threading.get_ident())
            return read(**kwargs)

        monkeypatch.setattr(opencode_ops, "read_opencode_go_usage", tracked)
        async with server.lifespan(server.app):
            assert hub.snapshot()["opencode_usage"]["totals"]
            assert len(calls) == 1 and calls[0] != threading.get_ident()
        await asyncio.sleep(0)

    asyncio.run(run())
