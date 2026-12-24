"""Exercise the real runner lifecycle against the isolated pytest server."""
import asyncio
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import db
import server


@pytest.fixture
def recovery(tmp_path, monkeypatch):
    hub = server.SwarmHub()
    hub.snapshot = Mock(return_value={})
    hub.broadcast = AsyncMock()
    spawn = AsyncMock(side_effect=AssertionError("No external processes"))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(server, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(server, "send_desktop_notify", Mock())
    monkeypatch.setattr(db, "save_run", Mock())
    monkeypatch.setattr(db, "list_knowledge_entries", Mock(return_value=[]))
    monkeypatch.setattr(server.cognitive_ops, "parse_cognitive_command", Mock(return_value=(None, "Recover")))
    rt = server.SlotRuntime(slot_id=6, status="running", run_id="recovery-run",
                            project_id=db.DEFAULT_PROJECT_ID, prompt="Recover", cwd=str(tmp_path), started_at=1.0)
    hub.runtimes[6] = rt
    return SimpleNamespace(hub=hub, rt=rt, db=db, cognitive=server.cognitive_ops,
                           spawn=spawn, cwd=tmp_path, cfg={"code": "UNIT-06", "name": "Recovery", "provider": "codex"})


async def _allow_injected_failure(coro, failure):
    """Recovery must happen whether the runner reports or re-raises the error."""
    try:
        await asyncio.wait_for(coro, timeout=1)
    except type(failure) as caught:
        assert caught is failure


@pytest.mark.parametrize("stage", ["parse_command", "recall_database"])
def test_ollama_preparation_failure_finishes_run(recovery, stage):
    r = recovery
    failure = RuntimeError(f"preparation failed: {stage}")
    hook = (r.cognitive.parse_cognitive_command if stage == "parse_command"
            else r.db.list_knowledge_entries)
    hook.side_effect = failure

    async def scenario():
        r.rt.done_event = asyncio.Event()
        await _allow_injected_failure(r.hub._run_ollama(
            r.rt, {**r.cfg, "provider": "ollama"}, "Recover", r.cwd,
            "stub-model", r.db.DEFAULT_PROJECT_ID,
            web_mode="off", auto_learn=False,
        ), failure)

        hook.assert_called_once()
        r.spawn.assert_not_awaited()
        assert r.rt.done_event.is_set(), "Preparation errors must unblock mission waiters"
        assert r.rt.status == "error"
        assert r.rt.exit_code not in (None, 0)
        assert r.rt.finished_at is not None
        assert r.rt.process is None
        r.db.save_run.assert_called_once()
        record = r.db.save_run.call_args.args[0]
        assert record["status"] == "error"
        assert record["run_id"] == r.rt.run_id
        assert record["project_id"] == r.rt.project_id

    asyncio.run(scenario())


def test_codex_save_failure_still_releases_done_event(recovery):
    r = recovery
    failure = sqlite3.OperationalError("injected database write failure")
    r.db.save_run.side_effect = failure

    async def scenario():
        r.rt.done_event = asyncio.Event()
        stdout, stderr = asyncio.StreamReader(), asyncio.StreamReader()
        stdout.feed_eof()
        stderr.feed_eof()
        proc = SimpleNamespace(
            stdin=None, stdout=stdout, stderr=stderr,
            wait=AsyncMock(return_value=0), returncode=0,
        )
        r.spawn.side_effect = None
        r.spawn.return_value = proc
        await _allow_injected_failure(r.hub._run_codex(
            r.rt, r.cfg, "Recover", r.cwd, "stub-model", "medium",
            "read-only", [], None, False, r.db.DEFAULT_PROJECT_ID,
        ), failure)

        r.spawn.assert_awaited_once()
        proc.wait.assert_awaited_once()
        r.db.save_run.assert_called_once()
        assert r.db.save_run.call_args.args[0]["status"] == "done"
        assert r.rt.process is None
        assert r.rt.finished_at is not None
        assert r.rt.done_event.is_set(), "Persistence failure must not block the pipeline"

    asyncio.run(scenario())


def test_stop_slot_cancels_task_without_process(recovery):
    r = recovery

    async def scenario():
        r.rt.done_event = asyncio.Event()
        started = asyncio.Event()
        cleaned = asyncio.Event()

        async def pending_runner():
            try:
                started.set()
                await asyncio.Event().wait()
            finally:
                cleaned.set()
                r.rt.done_event.set()

        task = asyncio.create_task(pending_runner())
        r.rt.task = task  # Assumed minimal task ownership contract; see module docstring.
        try:
            await asyncio.wait_for(started.wait(), timeout=1)
            assert r.rt.process is None
            result = await asyncio.wait_for(r.hub.stop_slot(r.rt.slot_id), timeout=1)
            await asyncio.sleep(0)  # Deliver cancellation even if stop does not await the task.
            assert task.cancelled(), "stop_slot must cancel a runner before it has a process"
            assert cleaned.is_set()
            assert r.rt.done_event.is_set()
            assert r.rt.status == "stopped"
            assert result == {"slot_id": r.rt.slot_id, "status": "stopped"}
            r.spawn.assert_not_awaited()
        finally:
            # Also clean up when a regression assertion fails; no orphan tasks.
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_recover_interrupted_across_projects_only_once(tmp_path):
    path = tmp_path / "recovery.sqlite"
    db.init_db(path)
    for n, status in enumerate(("running", "done", "running")):
        db.save_pipeline({"id": str(n), "project_id": str(n), "title": "plan", "status": status,
                              "stage": "QA", "planner_slot": 4, "builder_slot": 5, "qa_slot": 7}, db_path=path)
        db.upsert_kanban({"id": str(n), "project_id": str(n), "title": "task", "prompt": "check", "cwd": str(tmp_path),
                              "run_id": f"run-{n}", "slot_id": 4, "use_worktree": 1, "column_name": status}, db_path=path)
    db.recover_interrupted(path)
    before = db.list_pipelines(db_path=path)
    db.recover_interrupted(path)
    assert db.list_pipelines(db_path=path) == before
    for pipe in before:
        assert pipe["status"] == ("done" if pipe["id"] == "1" else "stopped")
        if pipe["id"] != "1":
            assert pipe["finished_at"] and pipe["stage"].endswith("QA")
    assert {r["column_name"] for r in db.list_kanban(db_path=path)} == {"done", "review"}


def test_real_child_stalls_then_slot_can_send_large_answer(tmp_path, monkeypatch):
    import sys
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "lab.db")
    db.init_db(default_cwd=str(tmp_path))
    monkeypatch.setattr(server, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(server, "IDLE_TIMEOUT", 0.6)
    monkeypatch.setattr(server, "send_desktop_notify", Mock())
    hub = server.SwarmHub()
    monkeypatch.setattr(server, "hub", hub)
    expected = "línea 🌱\n" * 100000 + "FIN"
    command = [sys.executable, "-c", "import time;time.sleep(30)"]
    monkeypatch.setattr(server, "codex_command", lambda *a: command)

    async def exercise():
        rt = hub.runtimes[4]
        await hub.dispatch_slot(4, "wait", str(tmp_path), sandbox="read-only")
        await asyncio.wait_for(rt.done_event.wait(), timeout=5)
        assert rt.status == "stopped" and rt.process is None
        command[-1] = """import json
print(json.dumps({"item":{"type":"agent_message","text":"línea 🌱\\n"*100000+"FIN"}},ensure_ascii=False))"""
        monkeypatch.setattr(server, "IDLE_TIMEOUT", 30)
        await hub.dispatch_slot(4, "long", str(tmp_path), sandbox="read-only")
        await asyncio.wait_for(rt.done_event.wait(), timeout=8)
        assert rt.status == "done" and rt.last_message == expected
        assert db.get_latest_runs_by_slot()[4]["last_message"] == expected
        assert server.SwarmHub().runtimes[4].last_message == expected
        db.add_chat_message({"id": "large", "content": expected, "role": "assistant", "project_id": rt.project_id})
        preview = hub.snapshot()["chat_messages"][-1]
        assert preview["content_truncated"] and preview["content"] == expected[:24000]
        assert (await server.api_chat_content("large", rt.project_id))["content"] == expected
        with pytest.raises(server.HTTPException):
            await server.api_chat_content("large", "wrong-project")
    asyncio.run(exercise())


def test_unconfirmed_termination_keeps_slot_reserved(recovery, monkeypatch):
    rt = recovery.rt
    rt.slot_id = 4
    recovery.hub.runtimes[4] = rt
    proc = SimpleNamespace(returncode=None, terminate=Mock(side_effect=PermissionError()))
    rt.process = proc
    recovery.cognitive.parse_cognitive_command.side_effect = RuntimeError("failed during preparation")

    async def run():
        rt.done_event = asyncio.Event()
        await recovery.hub._run_ollama(rt, recovery.cfg, "test", recovery.cwd, "mock", rt.project_id)
        assert rt.status == "error" and rt.done_event.is_set() and rt.process is proc
        with pytest.raises(server.HTTPException) as error:
            await recovery.hub.dispatch_slot(4, "new", str(recovery.cwd))
        assert error.value.status_code == 409

    asyncio.run(run())
