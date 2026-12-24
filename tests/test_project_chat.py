"""Project boundaries for Studio Chat history, sessions, and the supervisor inbox."""
import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

import db
import server


def test_chat_persists_across_process_restart(tmp_path):
    """A second interpreter must recover disk state, without reseeding it."""
    repo = Path(__file__).resolve().parents[1]
    bootstrap = """
import json
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path.cwd() / "tests"))
from _isolation import isolate_application
isolate_application(Path(sys.argv[1]), pytest.MonkeyPatch())
import db
import server
"""
    writer = """
for pid in ("restart-p1", "restart-p2"):
    db.upsert_project({"id": pid, "name": pid, "cwd": sys.argv[1], "inject_context": False})
    for i, role in enumerate(("user", "assistant")):
        db.add_chat_message({
            "id": f"{pid}-{i}", "project_id": pid, "role": role,
            "content": f"{pid}: mensaje {i} — persistido", "created_at": i,
        })
server.hub.config["active_project_id"] = "restart-p1"
server.save_config(server.hub.config)
print(json.dumps({pid: db.list_chat_messages(pid)
                  for pid in ("restart-p1", "restart-p2")}))
"""
    reader = """
assert server.hub.config["active_project_id"] == "restart-p1"
restored = {}
for pid in ("restart-p1", "restart-p2"):
    server.hub.config["active_project_id"] = pid
    restored[pid] = server.hub.snapshot()["chat_messages"]
print(json.dumps(restored))
"""
    results = []
    for script in (writer, reader):
        result = subprocess.run(
            [sys.executable, "-c", bootstrap + script, str(tmp_path / "restart")], check=False,
            cwd=repo, capture_output=True, text=True, timeout=20,
        )
        assert result.returncode == 0, result.stderr
        results.append(json.loads(result.stdout))
    written, restored = results
    assert restored == written
    for pid in ("restart-p1", "restart-p2"):
        assert [(m["id"], m["project_id"], m["role"], m["content"], m["created_at"])
                for m in restored[pid]] == [
            (f"{pid}-{i}", pid, role, f"{pid}: mensaje {i} — persistido", i)
            for i, role in enumerate(("user", "assistant"))
        ]


@pytest.fixture
def project_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "projects.db")
    db.init_db(default_cwd=str(tmp_path))
    for pid in ("p1", "p2"):
        db.upsert_project({"id": pid, "name": pid, "cwd": str(tmp_path), "inject_context": False})
    return tmp_path


def add_messages(count=100):
    for i in range(count):
        for pid in ("p1", "p2"):
            db.add_chat_message({
                "id": f"{pid}-{i}", "project_id": pid, "role": "user",
                "content": f"{pid}: {i}", "created_at": i,
            })


@pytest.mark.parametrize("limit", [0, 1, 12, 80, 120])
def test_latest_messages_are_chronological_and_project_scoped(project_db, limit):
    add_messages()
    for pid in ("p1", "p2"):
        messages = db.list_chat_messages(pid, limit)
        assert [m["id"] for m in messages] == [f"{pid}-{i}" for i in range(max(0, 100-limit), 100)]
        assert all(m["project_id"] == pid for m in messages)
    assert len(db.list_chat_messages("p1")) == 80


def test_clear_chat_preserves_other_project(project_db):
    add_messages(3)
    before = db.list_chat_messages("p2")
    db.clear_chat_messages("p1")
    assert db.list_chat_messages("p1") == []
    assert db.list_chat_messages("p2") == before


def test_supervisor_inbox_filters_before_limit_and_keeps_global_bridge(project_db):
    for i, (pid, status) in enumerate([("p1", "pending"), ("p2", "pending"), ("p1", "answered")]):
        db.add_supervisor_inbox({"id": str(i), "project_id": pid, "message": pid, "status": status, "created_at": i})
    assert [m["id"] for m in db.list_supervisor_inbox(1, project_id="p1")] == ["2"]
    assert [m["id"] for m in db.list_supervisor_inbox(1, True, project_id="p1")] == ["0"]
    assert len(db.list_supervisor_inbox(only_pending=True)) == 2
    assert len(db.list_supervisor_inbox()) == 3


def make_hub(monkeypatch, provider="codex"):
    monkeypatch.setattr(server, "load_config", lambda: {
        "active_project_id": "p1",
        "slots": [{"id": 1, "code": "UNIT-01", "name": "Test", "provider": provider}],
    })
    return server.SwarmHub()


@pytest.mark.parametrize("provider", ["codex", "opencode"])
def test_dispatch_resumes_only_the_projects_own_thread(project_db, monkeypatch, provider):
    hub = make_hub(monkeypatch, provider)
    monkeypatch.setattr(server, "is_recipe_worker_busy", lambda: False)
    monkeypatch.setattr(server, "read_slot_models", lambda _: [{"slug": "test"}])
    monkeypatch.setattr(server, "supervisor_recommend", lambda *a, **kw: {"model": "test", "effort": "medium", "reason": "test"})
    monkeypatch.setattr(server.git_ops, "git_repo_root", lambda _: None)
    received = []

    async def runner(rt, cfg, prompt, cwd, model, *args):
        resume_tid = args[3] if provider == "codex" else args[1]
        received.append((rt.project_id, resume_tid))
        hub.remember_thread(rt, f"thread-{rt.project_id}")
        rt.status = "done"

    monkeypatch.setattr(hub, f"_run_{provider}", runner)

    async def exercise():
        for pid in ("p1", "p2", "p1", "p2"):
            hub.config["active_project_id"] = pid
            await hub.dispatch_slot(1, "hello", str(project_db), resume=True)
            await asyncio.sleep(0)
            assert hub.runtimes[1].to_public()["project_id"] == pid

    asyncio.run(exercise())
    assert received == [("p1", None), ("p2", None), ("p1", "thread-p1"), ("p2", "thread-p2")]
    assert hub.project_threads == {("p1", 1): "thread-p1", ("p2", 1): "thread-p2"}


def save_run(pid, sid, tid, timestamp):
    record = dict.fromkeys((
        "mission_id", "model", "effort", "routing_reason", "exit_code", "cwd",
        "worktree_path", "worktree_branch", "prompt", "last_message", "finished_at",
    ))
    record.update(run_id=f"{pid}-{sid}-{timestamp}", project_id=pid, slot_id=sid,
                  thread_id=tid, started_at=timestamp, status="done", input_tokens=0, output_tokens=0)
    db.save_run(record)


def test_threads_restore_and_clear_only_selected_project(project_db, monkeypatch):
    add_messages(2)
    save_run("p1", 1, "old", 1)
    save_run("p1", 1, "thread-p1", 2)
    save_run("p1", 3, "thread-p1-slot3", 3)
    save_run("p2", 1, "thread-p2", 4)
    hub = make_hub(monkeypatch)
    assert hub.project_threads == {
        ("p1", 1): "thread-p1", ("p1", 3): "thread-p1-slot3", ("p2", 1): "thread-p2",
    }
    assert hub.runtimes[1].project_id == "p2"
    # A late event from a cleared project's running process must not revive its session.
    rt = hub.runtimes[1]
    rt.project_id, rt.thread_id = "p1", "thread-p1"
    hub.clear_project_chat("p1")
    hub.remember_thread(rt, "late-thread-p1")
    assert rt.thread_id is None
    assert hub.project_threads == {("p2", 1): "thread-p2"}
    assert db.get_project_threads() == hub.project_threads
    assert db.list_chat_messages("p1") == []
    assert len(db.list_chat_messages("p2")) == 2
    assert make_hub(monkeypatch).project_threads == hub.project_threads


def test_new_session_does_not_restore_older_thread(project_db):
    save_run("p1", 1, "old", 1)
    save_run("p1", 1, None, 2)
    assert db.get_project_threads() == {}


def test_snapshot_filters_inbox_and_supervisor_typing(project_db, monkeypatch):
    hub = make_hub(monkeypatch)
    hub.config["slots"] = []
    monkeypatch.setattr(server.opencode_ops, "read_opencode_go_usage", lambda **kw: {})
    monkeypatch.setattr(server.docs_ops, "read_all_docs", lambda pid: {})
    monkeypatch.setattr(server.ollama_ops, "is_game_mode_active", lambda: False)
    monkeypatch.setattr(server, "read_eter_theme", dict)
    for pid in ("p1", "p2"):
        db.add_supervisor_inbox({"id": pid, "project_id": pid, "message": pid})
    hub.supervisor_typing_projects.add("p1")
    for pid in ("p1", "p2"):
        hub.config["active_project_id"] = pid
        snapshot = hub.snapshot()
        assert [i["project_id"] for i in snapshot["supervisor_inbox"]] == [pid]
        assert snapshot["antigravity_bridge"]["pending_count"] == 1
        assert snapshot["antigravity_bridge"]["supervisor_typing"] is (pid == "p1")


def test_legacy_supervisor_cannot_post_into_leader_chat(project_db, monkeypatch):
    hub = make_hub(monkeypatch)
    hub.config["active_project_id"] = "p2"
    monkeypatch.setattr(server, "hub", hub)
    db.add_supervisor_inbox({"id": "pending-p1", "project_id": "p1", "message": "question"})
    endpoint = next(r.endpoint for r in server.app.routes if r.path == "/api/supervisor/reply")
    with pytest.raises(server.HTTPException) as exc:
        asyncio.run(endpoint())
    assert exc.value.status_code == 409
    assert db.list_chat_messages("p1") == db.list_chat_messages("p2") == []
    assert db.get_supervisor_inbox_item("pending-p1")["status"] == "pending"
