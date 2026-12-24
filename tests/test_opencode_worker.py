"""Exercise real approval, dispatch, subprocess and persistence with a local Go stub."""
import asyncio
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from test_hierarchy import env as controller_env  # noqa: F401 - shared fixture
from test_hierarchy import submit, task, version

import db
import hierarchy
import hierarchy_provider as provider
import mission_checks
import ollama_ops
import opencode_ops
import server
import worker_tools
from mission_workspace import Workspace

CLI = r'''
import json, os, signal, subprocess, sys, time
from pathlib import Path

root = Path(__file__).parent
mode = os.environ["STUB_MODE"]
if sys.argv[1:] == ["models"]:
    print("opencode-go/demo")
    sys.exit(1 if mode == "error" else 0)
payload = sys.stdin.read()
keys = ("OPENCODE_CONFIG_CONTENT", "OPENCODE_PERMISSION", "OPENCODE_CONFIG",
        "OPENCODE_CONFIG_DIR", "OPENCODE_DISABLE_PROJECT_CONFIG",
        "OPENCODE_DISABLE_CLAUDE_CODE", "CODEX_HOME", "PWD", "NO_COLOR", "TMPDIR")
env = {key: os.environ.get(key) for key in keys}
config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
if config["permission"].get("edit") == "allow":
    Path("sample.txt").write_text("changed")
pids = [os.getpid()]
if mode == "sleep":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
    pids.append(child.pid)
    def finish(*_):
        child.wait(timeout=1)
        sys.exit(0)
    signal.signal(signal.SIGTERM, finish)
record = dict(argv=sys.argv, env=env, cwd=os.getcwd(), payload=payload, pids=pids, pgid=os.getpgrp())
(root / "pending").write_text(json.dumps(record))
(root / "pending").replace(root / "call.json")
if mode == "sleep":
    time.sleep(20)
if mode in ("echo", "private", "boundary", "nonzero"):
    line = os.environ.get("PRIVATE_LINE", "failure")
    if mode == "echo":
        line = "permission denied " + payload
    if mode == "boundary":
        # The provider reads the last 64,000 bytes on failure. Split a key at both edges.
        line = "permission denied ".ljust(63991, ".") + line.ljust(64009, "!")
    sys.stderr.buffer.write(line.encode())
    sys.exit(23)
result = dict(status="DONE", summary="ok", output="valid", error_detail=None)
event = dict(type="text", part=dict(text=json.dumps(result)))
if mode == "stderr":
    print(json.dumps(event), file=sys.stderr)
    sys.exit(0)
if mode in ("json-error", "early-error"):
    print(json.dumps(dict(type="error", error=dict(name="APIError", data=dict(message="usage limit PRIVATE")))))
if mode == "early-error":
    print("x" * 2000010)
if mode == "error":
    print("permission denied PRIVATE", file=sys.stderr)
print(json.dumps(event), flush=True)
if mode == "noise":
    result["output"] = "PRIVATE"
    print(json.dumps(dict(type="text", part=dict(text=json.dumps(result)))), file=sys.stderr)
sys.exit(19 if mode == "error" else 0)
'''


@pytest.fixture
def go(controller_env, tmp_path, monkeypatch):  # noqa: F811 - pytest injection
    e = controller_env
    e.root = tmp_path / ".pytest_cache" / "project"
    e.root.mkdir(parents=True)
    (e.root / "sample.txt").write_text("original")
    e.project = db.upsert_project({**e.project, "cwd": str(e.root)})
    e.cli = tmp_path / "opencode"
    e.cli.write_text(f"#!{sys.executable}\n" + CLI)
    e.cli.chmod(0o700)
    e.call = tmp_path / "call.json"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(opencode_ops, "OPENCODE_BIN", str(e.cli))
    monkeypatch.setattr(opencode_ops, "OPENCODE_DB", tmp_path / "go.db")
    monkeypatch.setattr(worker_tools, "TOOL_HOME", tmp_path / "kit")
    monkeypatch.setattr(worker_tools, "STUDIO", tmp_path)
    helper = tmp_path / "tools/workspace_exec.py"
    helper.parent.mkdir()
    helper.touch()
    monkeypatch.setattr(provider, "BWRAP", tmp_path / "bwrap")
    provider.BWRAP.touch(mode=0o700)
    monkeypatch.setenv("STUB_MODE", "ok")
    monkeypatch.setenv("OPENCODE_PERMISSION", '{"*":"allow"}')
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "other.json"))
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "other"))
    e.storage = mission_checks.storage("test", "a" * 32)
    monkeypatch.setattr(mission_checks, "new_key", lambda: "a" * 32)
    e.tree = e.storage / "tree"
    for path in (db.DB_PATH, e.storage, e.tree, e.root, e.cli, e.call, helper,
                 provider.BWRAP, opencode_ops.OPENCODE_DB, worker_tools.TOOL_HOME,
                 Path(tempfile.gettempdir()), Path(e.project["cwd"])):
        assert path.resolve().is_relative_to(tmp_path)
    assert db.DB_PATH.is_file()
    e.slot = {"provider": "opencode", "code": "UNIT-07", "id": 7,
              "model": "opencode-go/test-model", "sandbox": "workspace-write"}
    e.tasks = [task("edit", "Go")]
    e.roster.side_effect = lambda: {1: "Leader", 4: "Critic", 7: e.tasks[0]["role"]}
    e.hub.hierarchy_roster = e.roster
    e.hub.get_slot_cfg = lambda sid: e.slot
    e.synthesis = AsyncMock(return_value="Síntesis")

    async def dispatch(hub, sid, **kwargs):
        if kwargs["worker"]:
            assert sid == e.slot["id"] and Path(kwargs["cwd"]) in (e.root, e.tree)
            return await server.SwarmHub.hierarchy_turn(hub, sid, **kwargs)
        if json.loads(kwargs["payload"]).get("phase") == "COMPLETED":
            return await e.synthesis()
        return await e.invoke(sid=sid, **kwargs)

    e.engine.invoke = dispatch.__get__(e.hub)
    return e


async def approve(go, write=True, network=False, wait=True):
    plan = await submit(go, allow_write=write, allow_network=network)
    assert plan["state"] == "WAITING_APPROVAL" and not go.call.exists()
    await submit(go, "Apruebo", wait=wait, **version(plan))
    return db.load_flows()["test"]


@pytest.mark.asyncio
@pytest.mark.parametrize("write,network,restriction,editable,terminal", [
    (False, False, "", False, False),
    (True, False, "", True, True),
    (True, True, "", True, True),
    (True, True, "read-only", False, False),
    (True, True, "missing-sandbox", False, False),
    (True, True, "read-only-role", False, False),
    (True, True, "bwrap", True, False),
    (True, True, "helper", True, False),
])
async def test_worker_permissions(go, tmp_path, write, network, restriction, editable, terminal):
    model = go.slot["model"]
    if restriction == "read-only":
        go.slot["sandbox"] = "read-only"
    elif restriction == "missing-sandbox":
        del go.slot["sandbox"]
    elif restriction == "read-only-role":
        go.tasks[0]["role"] = "Go · solo lectura"
    elif restriction == "bwrap":
        provider.BWRAP.chmod(0o600)
    elif restriction == "helper":
        (tmp_path / "tools/workspace_exec.py").unlink()
    if not write:
        go.slot["model"] = "  "
        model = "opencode-go/deepseek-v4-pro"
    state = await approve(go, write, network)
    call = json.loads(go.call.read_text())
    assert call["argv"] == [str(go.cli), "run", "--standalone", "--format", "json", "--model", model]
    assert state["routing"]["edit"]["model"] == model
    events = db.list_mission_events(state["mission_id"])
    start = next(row for row in events if row["event"] == "worker_started")
    prompt = call["payload"].encode()
    assert start["task_id"] == "edit"
    assert start["details"] == {
        "role": "Go", "model": model, "write": editable, "network": editable and network,
        "execute": terminal, "mcp": terminal,
        "prompt_bytes": len(prompt), "prompt_sha256": hashlib.sha256(prompt).hexdigest(),
    }
    env = call["env"]
    assert env["PWD"] == call["cwd"] == str(go.tree if write else go.root)
    assert env["TMPDIR"] == str(tmp_path)
    assert env["CODEX_HOME"] is env["OPENCODE_CONFIG"] is env["OPENCODE_PERMISSION"] is env["OPENCODE_CONFIG_DIR"] is None
    assert env["NO_COLOR"] == "1"
    assert env["OPENCODE_DISABLE_PROJECT_CONFIG"] == env["OPENCODE_DISABLE_CLAUDE_CODE"] == "true"
    cfg = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    permissions = cfg["permission"]
    assert permissions["*"] == permissions["external_directory"] == permissions.get("bash", "deny") == "deny"
    assert all(permissions[k] == "allow" for k in ("read", "glob", "grep", "list"))
    for key in ("edit", "write", "apply_patch"):
        assert (permissions.get(key) == "allow") is editable
    for key in ("execute", "mcp", "workspace*", "mcp__workspace__*"):
        assert (permissions.get(key) == "allow") is terminal
    assert ("mcp" in cfg) is terminal
    assert ("Usa execute" in call["payload"]) is terminal
    assert "Paso edit" in call["payload"]
    if terminal:
        mcp = cfg["mcp"]["workspace"]
        assert mcp["enabled"] and mcp["type"] == "local"
        assert mcp["command"] == [sys.executable, "-I", str(tmp_path / "tools/workspace_exec.py"),
                                  str(go.tree), "network" if network else "none"]
    assert state["state"] == "COMPLETED" and not state["busy"] and not state["error"]
    assert state["plan"]["tasks"][0]["status"] == "done"
    assert bool(state.get("applied")) is editable
    assert (go.root / "sample.txt").read_text() == ("changed" if editable else "original")


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,hint", [
    ("error", "permiso"), ("json-error", "cuota"), ("early-error", "cuota"),
    ("stderr", "proveedor"), ("noise", None),
])
async def test_only_successful_stdout_can_publish(go, monkeypatch, mode, hint):
    monkeypatch.setenv("STUB_MODE", mode)
    go.tasks.append(task("next", "Go", "edit"))
    state = await approve(go, network=True)
    tasks = state["plan"]["tasks"]
    assert state["state"] == "COMPLETED" and not state["busy"]
    assert "PRIVATE" not in str(state) + str(db.list_chat_messages("test"))
    if hint:
        assert [t["status"] for t in tasks] == ["error", "blocked"]
        assert hint in state["task_issues"]["edit"]
        assert state["error"] and not state.get("applied") and not state.get("can_resume")
        assert (go.root / "sample.txt").read_text() == "original"
    else:
        assert [t["output"] for t in tasks] == ["valid", "valid"]
        assert state["applied"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [True, False])
async def test_stop_process_group_and_persist(go, monkeypatch, cancel):
    monkeypatch.setenv("STUB_MODE", "sleep")
    monkeypatch.setattr(provider, "WORK_TIMEOUT", 3 if cancel else 0.8)
    go.tasks.append(task("next", "Go", "edit"))
    await approve(go, wait=False)
    job = go.engine.jobs["test"]
    async with asyncio.timeout(5):
        while not go.call.exists():
            await asyncio.sleep(0.01)
        call = json.loads(go.call.read_text())
        assert call["pgid"] == call["pids"][0] != os.getpgrp()
        assert (go.tree / "sample.txt").read_text() == "changed"
        assert db.load_flows()["test"]["plan"]["tasks"][0]["status"] == "working"
        if cancel:
            assert (await go.engine.cancel("test"))["cancelled"]
        else:
            await job
    for pid in call["pids"]:
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    state = db.load_flows()["test"]
    assert not state["busy"] and not go.engine.jobs and not go.engine.execution_grants
    assert not state.get("applied") and not any(e["state"] in ("working", "thinking") for e in state["events"])
    assert list(go.root.iterdir()) == [go.root / "sample.txt"]
    assert (go.root / "sample.txt").read_text() == "original"
    if cancel:
        events = db.list_mission_events(state["mission_id"])
        assert [row["event"] for row in events] == [
            "plan_created", "approved", "dispatched", "worker_started", "cancelled",
            "worker_finished", "copy_discarded",
        ]
        assert events[4]["details"] == {"origin": "user"}
        assert events[5]["details"]["diagnostic"] == "cancelado"
        assert events[5]["details"]["exit_code"] == 0  # stub handles SIGTERM
        assert state["state"] == "IDLE" and state["plan"] is state["approved"] is None
        assert "stage_key" not in state and not state.get("can_resume")
        assert not go.tree.exists()
        assert json.loads((go.storage / "manifest.json").read_text())["state"] == "rolled_back"
        go.engine.recover()
        assert go.engine.view("test")["state"] == "IDLE"
    else:
        events = db.list_mission_events(state["mission_id"])
        assert [row["event"] for row in events] == [
            "plan_created", "approved", "dispatched", "worker_started", "worker_finished",
        ]
        assert events[-1]["details"]["diagnostic"] == "timeout"
        assert events[-1]["details"]["exit_code"] == 0
        assert state["state"] == "COMPLETED" and state["can_resume"]
        assert [t["status"] for t in state["plan"]["tasks"]] == ["error", "blocked"]
        assert "Tiempo agotado" in state["task_issues"]["edit"] and go.tree.exists()


@pytest.mark.asyncio
async def test_cancel_during_copy_waits_for_thread(go, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    prepare = Workspace.prepare

    def slow(ws):
        entered.set()
        assert release.wait(3)
        return prepare(ws)

    monkeypatch.setattr(Workspace, "prepare", slow)
    await approve(go, wait=False)
    assert await asyncio.to_thread(entered.wait, 2)
    cancel = asyncio.create_task(go.engine.cancel("test"))
    await asyncio.sleep(0.05)
    release.set()
    assert (await cancel)["cancelled"]
    assert not go.tree.exists() and not go.call.exists()
    assert db.load_flows()["test"]["state"] == "IDLE"


@pytest.mark.asyncio
async def test_cancel_synthesis_preserves_commit_and_backup(go):
    started = asyncio.Event()

    async def pause():
        started.set()
        await asyncio.Event().wait()

    go.synthesis.side_effect = pause
    await approve(go, wait=False)
    await asyncio.wait_for(started.wait(), 3)
    assert (await go.engine.cancel("test"))["cancelled"]
    state = db.load_flows()["test"]
    assert state["state"] == "COMPLETED" and state["can_rollback"] and state["applied"] == 1
    assert all(e["state"] not in ("working", "thinking") for e in state["events"])
    assert (go.root / "sample.txt").read_text() == "changed"
    await go.engine.rollback(go.project, "main", state["plan"]["plan_id"], state["revision"])
    assert (go.root / "sample.txt").read_text() == "original"


def test_executable_and_model_discovery(go, monkeypatch):
    # Load a private module because the session isolation fixture disables discovery.
    monkeypatch.setenv("PATH", str(go.cli.parent) + os.pathsep + os.environ["PATH"])
    spec = importlib.util.spec_from_file_location("test_go", opencode_ops.__file__)
    ops = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ops)
    assert ops.OPENCODE_BIN == str(go.cli) and ops.OPENCODE_DB.is_relative_to(go.cli.parent)
    monkeypatch.setenv("STUB_MODE", "error")
    assert not ops.list_opencode_models(force=True)
    monkeypatch.setenv("STUB_MODE", "ok")
    assert ops.list_opencode_models(force=True)[0]["slug"] == "opencode-go/demo"
    go.cli.chmod(0o600)
    assert not ops.is_opencode_installed()


def test_grep_ignores_only_paths_inside_project(go):
    nested = go.root / "build"
    nested.mkdir()
    (nested / "generated.txt").write_text("original")
    result = ollama_ops.execute_fairy_tool("grep_code", {"query": "original"}, str(go.root))
    assert "sample.txt:1:" in result and "generated" not in result


@pytest.mark.asyncio
async def test_cancel_while_launch_returns_handle(go, monkeypatch):
    started, release = asyncio.Event(), asyncio.Event()
    launch = asyncio.create_subprocess_exec
    processes = []

    async def delayed(*args, **kwargs):
        child = await launch(*args, **kwargs)
        processes.append(child)
        started.set()
        await release.wait()
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", delayed)
    await approve(go, wait=False)
    await asyncio.wait_for(started.wait(), 3)
    cancel = asyncio.create_task(go.engine.cancel("test"))
    await asyncio.sleep(0.05)
    release.set()
    try:
        assert (await asyncio.wait_for(cancel, 3))["cancelled"]
        assert processes[0].returncode is not None
        assert db.load_flows()["test"]["state"] == "IDLE" and not go.tree.exists()
    finally:
        if processes[0].returncode is None:
            processes[0].kill()
            await processes[0].wait()


@pytest.mark.asyncio
async def test_cancel_during_publication_waits_and_rolls_back(go, monkeypatch):
    started, release = threading.Event(), threading.Event()
    commit = Workspace.commit

    def delayed(ws, **kwargs):
        result = commit(ws, **kwargs)
        started.set()
        assert release.wait(3)
        return result

    monkeypatch.setattr(Workspace, "commit", delayed)
    await approve(go, wait=False)
    assert await asyncio.to_thread(started.wait, 3)
    assert (go.root / "sample.txt").read_text() == "changed"
    cancel = asyncio.create_task(go.engine.cancel("test"))
    await asyncio.sleep(0.05)
    release.set()
    assert (await cancel)["cancelled"]
    state = db.load_flows()["test"]
    assert state["state"] == "IDLE" and not state.get("applying")
    assert (go.root / "sample.txt").read_text() == "original" and not go.tree.exists()


@pytest.mark.asyncio
async def test_login_launch_keeps_event_loop_free(go, monkeypatch, tmp_path):
    loop_thread = threading.get_ident()
    launches = []
    go.slot.update(provider="codex", name="Test")
    monkeypatch.setattr(server, "hub", go.hub)
    monkeypatch.setattr(server, "PROFILES_DIR", tmp_path / "profiles")
    monkeypatch.setattr(server, "CODEX_BIN", str(tmp_path / "codex"))
    monkeypatch.setattr(server.shutil, "which", lambda _: str(tmp_path / "kitty"))
    monkeypatch.setattr(server.subprocess, "Popen", lambda argv: launches.append((threading.get_ident(), argv)))
    assert (await server.api_slot_login(3))["ok"]
    assert launches[0][0] != loop_thread
    assert str(tmp_path / "profiles/slot-3") in launches[0][1][-1]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,diagnostic,code", [
    ("ok", None, 0),
    ("error", "permiso denegado", 19),
    ("json-error", "error de modelo", 0),
    ("nonzero", "salida distinta de cero", 23),
    ("missing", "binario no encontrado", None),
    ("denied", "permiso denegado", None),
])
async def test_mission_history(go, tmp_path, monkeypatch, mode, diagnostic, code):
    monkeypatch.setenv("STUB_MODE", mode)
    if mode == "missing":
        go.cli.unlink()
    if mode == "denied":
        go.cli.chmod(0o600)
    state = await approve(go)
    mid = state["mission_id"]
    assert db.DB_PATH.parent == tmp_path
    db.init_db()  # A second startup must preserve history.
    events = db.list_mission_events(mid, db.DB_PATH)
    assert not db.list_mission_events("another-mission")
    expected = ["plan_created", "approved", "dispatched", "worker_started", "worker_finished"]
    if mode == "ok":
        expected.append("copy_applied")
    assert [row["event"] for row in events] == expected
    assert all(row["mission_id"] == mid and row["revision"] == 1 for row in events)
    assert events[4]["task_id"] == "edit"
    output = events[4]["details"]
    assert output.get("diagnostic") == diagnostic
    assert output["exit_code"] == code and output["duration_ms"] >= 0
    assert output["stdout_bytes"] >= 0 and output["stderr_bytes"] >= 0
    if mode == "ok":
        assert output["stdout_bytes"] > 0 and output["stderr_bytes"] == 0
    if mode == "error":
        assert output["stderr_bytes"] == len(b"permission denied PRIVATE\n")
    assert "PRIVATE" not in str(events)
    assert state["plan"]["tasks"][0]["status"] == ("done" if mode == "ok" else "error")


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["private", "echo", "boundary"])
async def test_mission_log_excludes_private_input_and_stderr(go, monkeypatch, mode):
    secret = "sk-fake-PREFIXsensitive-MIDDLEsensitive-SUFFIXsensitive"
    email = "private-address@example.invalid"
    line = f"{secret} Authorization: Bearer fake-bearer api_key=fake-key {email} /home/fake-person/doc"
    monkeypatch.setenv("PRIVATE_LINE", line)
    monkeypatch.setenv("STUB_MODE", mode)
    # These markers enter the provider prompt only, never the user's chat message or plan.
    monkeypatch.setattr(hierarchy, "WORKER", f"STARTmarker {line} ENDmarker\n" + hierarchy.WORKER)
    state = await approve(go)
    prompt = json.loads(go.call.read_text())["payload"]
    assert secret in prompt and email in prompt
    rows = db.list_mission_events(state["mission_id"])
    assert rows[-1]["event"] == "worker_finished"
    output = rows[-1]["details"]
    assert set(output) == {"duration_ms", "exit_code", "stdout_bytes", "stderr_bytes", "diagnostic"}
    assert output["stderr_bytes"] == {
        "echo": len(("permission denied " + prompt).encode()),
        "boundary": 128000,
        "private": len(line.encode()),
    }[mode]
    assert output["exit_code"] == 23
    persisted = json.dumps(rows, ensure_ascii=False)
    database = db.DB_PATH.read_bytes()
    for fragment in (secret, email, "sk-fake", "PREFIXsensitive", "MIDDLEsensitive", "SUFFIXsensitive",
                     "Authorization", "fake-bearer", "fake-key", "private-address", "fake-person",
                     "STARTmarker", "ENDmarker", "entregas-", "especializado"):
        assert fragment not in persisted
        assert fragment.encode() not in database
    # Existing orchestration/chat state contains the approved task. The log must not duplicate it.
    assert "Paso edit" not in persisted and "dependencies" not in persisted


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_event_storage_failure_is_nonfatal(go, monkeypatch, cancel):
    with db._conn() as con:
        con.execute("""CREATE TRIGGER reject_events BEFORE INSERT ON mission_events
                       BEGIN SELECT RAISE(ABORT, 'storage failure'); END""")
    if cancel:
        monkeypatch.setenv("STUB_MODE", "sleep")
    state = await approve(go, wait=not cancel)
    if cancel:
        async with asyncio.timeout(5):
            while not go.call.exists():
                await asyncio.sleep(0.01)
            assert (await go.engine.cancel("test"))["cancelled"]
        state = db.load_flows()["test"]
        assert state["state"] == "IDLE" and not state["busy"] and not go.tree.exists()
        assert (go.root / "sample.txt").read_text() == "original"
    else:
        assert state["state"] == "COMPLETED" and state["applied"] == 1 and not state["error"]
        assert state["plan"]["tasks"][0]["status"] == "done"
        assert (go.root / "sample.txt").read_text() == "changed"
    assert not db.list_mission_events(state["mission_id"])


@pytest.mark.asyncio
@pytest.mark.parametrize("origin", ["stop_all", "shutdown"])
async def test_cancel_origin(go, monkeypatch, origin):
    monkeypatch.setenv("STUB_MODE", "sleep")
    state = await approve(go, wait=False)
    async with asyncio.timeout(5):
        while not go.call.exists():
            await asyncio.sleep(0.01)
        if origin == "shutdown":
            await go.engine.shutdown()
        else:
            go.hub.coordinator = go.engine
            go.hub.runtimes = {}
            monkeypatch.setattr(server, "hub", go.hub)
            await server.api_stop_all()
    events = db.list_mission_events(state["mission_id"])
    assert [row["details"] for row in events if row["event"] == "cancelled"] == [{"origin": origin}]
    assert any(row["event"] == "copy_discarded" for row in events) == (origin == "stop_all")


@pytest.mark.asyncio
async def test_codex_capacity_attempts_and_invalid_answer(go, tmp_path, monkeypatch):
    go.slot.update(server.DEFAULT_SLOTS[2])
    go.tasks[0]["role"] = "UNIT-03 · private@example.invalid · Backend & Sistemas"
    go.roster.side_effect = lambda: {1: "Leader", 4: "Critic", 3: go.tasks[0]["role"]}
    monkeypatch.setattr(server, "PROFILES_DIR", tmp_path / "profiles")
    monkeypatch.setattr(server, "CODEX_BIN", str(go.cli))
    monkeypatch.setattr(server, "read_slot_models", lambda _: [{"slug": "first"}, {"slug": "gpt-6-luna"}])
    monkeypatch.setattr(server, "supervisor_recommend", lambda *a, **kw: {"model": "first"})
    go.cli.write_text(f"#!{sys.executable}\n" + """
import sys
from pathlib import Path
data = sys.stdin.buffer.read()
if sys.argv[sys.argv.index("-m")+1] == "first":
    print('{"type":"error","message":"at capacity"}')
    sys.exit(1)
sys.stderr.buffer.write(data)
Path(sys.argv[sys.argv.index("-o")+1]).write_text("invalid")
""")
    state = await approve(go)
    events = db.list_mission_events(state["mission_id"])
    assert [row["event"] for row in events[3:]] == ["worker_started", "worker_finished"] * 2
    first, error, retry, invalid = [row["details"] for row in events[3:]]
    assert first["model"] == "first" and retry["model"] == "gpt-6-luna"
    assert first["role"] == "Backend & Sistemas" and "private@" not in str(events)
    assert first["execute"] and not first["network"] and not first["mcp"]
    assert first["prompt_sha256"] == retry["prompt_sha256"]
    assert error["exit_code"] == 1 and invalid["exit_code"] == 0
    assert invalid["stderr_bytes"] == retry["prompt_bytes"]
    assert error["diagnostic"] == invalid["diagnostic"] == "error de modelo"
    assert state["plan"]["tasks"][0]["status"] == "error"
