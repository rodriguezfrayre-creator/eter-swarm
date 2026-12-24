"""No providers are contacted. Quota errors come from a local process stub."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import mcp_server
import server


@pytest.fixture
def hub(monkeypatch):
    instance = server.SwarmHub()
    monkeypatch.setattr(server, "hub", instance)
    monkeypatch.setattr(instance, "snapshot", dict)
    monkeypatch.setattr(instance, "dispatch_slot", AsyncMock(return_value={"slot_id": 5}))
    for sid, rt in instance.runtimes.items():
        rt.auth = {"logged_in": sid in (5, 6, 7)}
    monkeypatch.setattr(server, "read_slot_quota", lambda *_: {"available": True, "primary_free": 75})
    return instance


@pytest.mark.parametrize("tool", ["swarm_dispatch", "swarm_pipeline", "swarm_run_dag", "swarm_supervisor_reply"])
def test_mcp_cannot_launch_or_approve(hub, monkeypatch, tool):
    send = Mock()
    monkeypatch.setattr(mcp_server, "http_json", send)
    with pytest.raises(ValueError):
        mcp_server.call_tool(tool, {"slot_id": 5, "prompt": "Check"})
    send.assert_not_called()
    hub.dispatch_slot.assert_not_awaited()


def test_skip_exhausted_and_incompatible_units(hub, monkeypatch):
    monkeypatch.setattr(server, "read_slot_quota", lambda s, *_: {
        "available": True, "secondary_free": 0 if s["id"] == 5 else 80,
    })
    assert hub.find_failover_slot(4, sandbox="read-only") == 7
    hub.runtimes[7].auth["logged_in"] = False
    assert hub.find_failover_slot(4, sandbox="read-only") is None
    assert 6 not in hub.runtimes
    assert hub.find_failover_slot(4) is None


@pytest.mark.parametrize("worktree,enabled,expected", [
    (True, True, None), (False, False, None), (False, True, 5),
])
def test_quota_failure_keeps_assignment_and_context(hub, monkeypatch, tmp_path, worktree, enabled, expected):
    async def simulate():
        stream = asyncio.StreamReader()
        stream.feed_data(b'{"status":429,"error":"rate_limit_exceeded"}\n')
        stream.feed_eof()
        out = asyncio.StreamReader()
        out.feed_eof()
        proc = SimpleNamespace(stdin=None, stdout=out, stderr=stream, wait=AsyncMock(return_value=1))
        monkeypatch.setattr(server.asyncio, "create_subprocess_exec", AsyncMock(return_value=proc))
        monkeypatch.setattr(server.db, "save_run", Mock())
        rt = hub.runtimes[4]
        rt.run_id, rt.status, rt.cwd = "sample", "running", str(tmp_path)
        rt.prompt = "Review"
        rt.worktree_path = str(tmp_path) if worktree else None
        await hub._run_codex(rt, hub.get_slot_cfg(4), "Context + Review", tmp_path,
                             "test", "medium", "read-only", [], None, enabled, "origin")
        assert rt.in_cooldown() and rt.failover_to == expected
        if expected is None:
            hub.dispatch_slot.assert_not_awaited()
            if worktree:
                assert rt.worktree_path == str(tmp_path) and "worktree" in rt.last_message
        else:
            call = hub.dispatch_slot.call_args.kwargs
            assert call["slot_id"] == expected and call["allow_failover"] is False
            assert call["project_id"] == "origin" and call["sandbox"] == "read-only"
            assert call["prompt"] == "Review"

    asyncio.run(simulate())


def test_stale_chat_rejected_before_save_or_dispatch(hub, monkeypatch):
    save = Mock()
    monkeypatch.setattr(server.db, "add_chat_message", save)
    with pytest.raises(server.HTTPException) as error:
        asyncio.run(server.api_chat_send(server.ChatReq(message="Test", project_id="previous")))
    assert error.value.status_code == 409
    save.assert_not_called()
    hub.dispatch_slot.assert_not_awaited()


def test_cleanup_refuses_live_worktree(hub, tmp_path, monkeypatch):
    rt = hub.runtimes[5]
    rt.repo_root = rt.worktree_path = str(tmp_path)
    rt.status = "running"
    cleanup = Mock()
    monkeypatch.setattr(server.git_ops, "cleanup_worktree", cleanup)
    with pytest.raises(server.HTTPException) as error:
        asyncio.run(server.api_cleanup_worktree(5))
    assert error.value.status_code == 409
    cleanup.assert_not_called()
    assert rt.worktree_path == str(tmp_path)


def test_mcp_schema_includes_opencode():
    tools = {tool["name"]: tool["inputSchema"]["properties"] for tool in mcp_server.TOOLS}
    assert tools["swarm_diff"]["slot_id"]["maximum"] == 7
    assert "swarm_dispatch" not in tools


def test_snapshot_does_not_start_opencode_cli(monkeypatch):
    ops = server.opencode_ops
    monkeypatch.setattr(ops, "_MODELS_CACHE", None)
    monkeypatch.setattr(ops, "_USAGE_CACHE", None)
    discover = Mock(side_effect=AssertionError("CLI must run only on auth refresh"))
    monkeypatch.setattr(ops, "list_opencode_models", discover)
    snapshot = server.hub.snapshot()
    assert next(s for s in snapshot["slots"] if s["id"] == 7)["available_models"]
    discover.assert_not_called()


def test_opencode_quota_recovers_without_new_messages(tmp_path, monkeypatch):
    import json
    import sqlite3

    ops = server.opencode_ops
    path = tmp_path / "usage.db"
    now = 1_800_000_000
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE session_message (type TEXT, time_created REAL, data TEXT)")
        con.execute("INSERT INTO session_message VALUES ('assistant', ?, ?)", (
            (now - 5 * 3600 + 1) * 1000,
            json.dumps({"model": {"id": "example", "providerID": "opencode-go"}, "cost": 12}),
        ))
    monkeypatch.setattr(ops, "OPENCODE_DB", path)
    monkeypatch.setattr(ops, "_USAGE_CACHE", None)
    monkeypatch.setattr(ops.time, "time", lambda: now)
    assert ops.read_opencode_go_usage()["totals"]["free_5h_pct"] == 0
    now += 61
    assert ops.read_opencode_go_usage()["totals"]["free_5h_pct"] == 100


@pytest.mark.parametrize("path", [
    "/api/slots/{slot_id}/dispatch", "/api/slots/{slot_id}/diff-feedback", "/api/missions",
    "/api/pipeline", "/api/kanban/{task_id}/launch", "/api/kanban/run-ready", "/api/dispatch",
])
def test_legacy_http_routes_fail_closed(hub, path):
    routes = [r for r in server.app.routes if r.path == path and "POST" in r.methods]
    assert len(routes) == 1
    with pytest.raises(server.HTTPException) as exc:
        asyncio.run(routes[0].endpoint())
    assert exc.value.status_code == 409
    hub.dispatch_slot.assert_not_awaited()
