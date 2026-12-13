"""Phase 2 tests: Multi-Project Workspaces, Docs & Shared Memory, Kanban DAG, and MCP Server."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import db
import docs_ops


def test_projects_and_kanban_dag_unblocking(tmp_path: Path) -> None:
    dbp = tmp_path / "p2.db"
    db.init_db(dbp, default_cwd=str(tmp_path))

    p = db.upsert_project(
        {"id": "proj-alpha", "name": "Alpha", "cwd": str(tmp_path), "quality_gates": ["pytest -q"], "inject_context": True},
        db_path=dbp,
    )
    assert p["id"] == "proj-alpha"
    assert p["quality_gates"] == ["pytest -q"]

    db.upsert_kanban(
        {"id": "t1", "project_id": "proj-alpha", "title": "Base", "prompt": "p1", "column_name": "backlog", "slot_id": 1, "depends_on": "", "cwd": str(tmp_path), "use_worktree": 1, "run_id": None},
        db_path=dbp,
    )
    db.upsert_kanban(
        {"id": "t2", "project_id": "proj-alpha", "title": "Child", "prompt": "p2", "column_name": "backlog", "slot_id": 3, "depends_on": "t1", "cwd": str(tmp_path), "use_worktree": 1, "run_id": None},
        db_path=dbp,
    )

    # Initially only t1 is unblocked
    ready = db.get_unblocked_backlog("proj-alpha", db_path=dbp)
    assert [r["id"] for r in ready] == ["t1"]

    # After t1 is approved (done), t2 becomes unblocked
    db.update_kanban_fields("t1", db_path=dbp, column_name="done")
    ready2 = db.get_unblocked_backlog("proj-alpha", db_path=dbp)
    assert [r["id"] for r in ready2] == ["t2"]


def test_docs_memory_read_write_and_context_injection(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(docs_ops, "CONFIG_ROOT", tmp_path)
    monkeypatch.setattr(docs_ops, "GLOBAL_CONTEXT_FILE", tmp_path / "CONTEXTO_ETER.md")
    monkeypatch.setattr(docs_ops, "PROJECTS_DOCS_DIR", tmp_path / "projects")

    docs = docs_ops.read_all_docs("demo-proj")
    assert "CONTEXTO_ETER.md" in docs
    assert "SPEC.md" in docs
    assert "Ryzen 5 4500" in docs["CONTEXTO_ETER.md"]

    docs_ops.write_doc("demo-proj", "DECISIONS.md", "# Decisiones\n- Usar SQLite + Markdown.")
    ctx = docs_ops.build_injected_context("demo-proj", "Demo")
    assert "Usar SQLite + Markdown" in ctx
    assert "Proyecto: Demo" in ctx


def test_mcp_server_tools_list_handshake() -> None:
    mcp_py = Path("/home/eter/.gemini/antigravity/scratch/eter-swarm/mcp_server.py")
    py = Path("/home/eter/.gemini/antigravity/scratch/eter-swarm/.venv/bin/python")
    reqs = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) + "\n"
    )
    res = subprocess.run([str(py), str(mcp_py)], input=reqs, capture_output=True, text=True, timeout=5)
    assert res.returncode == 0
    lines = [json.loads(ln) for ln in res.stdout.splitlines() if ln.strip()]
    assert lines[0]["result"]["serverInfo"]["name"] == "eter-swarm-mcp"
    tool_names = {t["name"] for t in lines[1]["result"]["tools"]}
    assert {"swarm_status", "swarm_dispatch", "swarm_pipeline", "swarm_diff", "swarm_read_docs", "swarm_write_doc", "swarm_run_dag"} <= tool_names
