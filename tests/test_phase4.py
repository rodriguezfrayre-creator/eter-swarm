"""Phase 4 tests: 2026 Fairy Cognitive Engine (AdaMEM, OptiLLM, TTD-DR, rStar, SmallCode, A-MEM) & Antigravity UNIT-00."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import cognitive_ops
import db
import web_ops


def test_cognitive_mode_classification_and_rstar_math() -> None:
    assert cognitive_ops.resolve_cognitive_mode("Hola", "auto", "auto") == "fast"
    assert cognitive_ops.resolve_cognitive_mode("Revisa el error en server.py", "auto", "auto") == "reflect"
    assert cognitive_ops.resolve_cognitive_mode("Investiga novedades de Hyprland 2026", "auto", "auto") == "deep"
    assert cognitive_ops.resolve_cognitive_mode("/deep Quickshell", "fast", "auto") == "deep"
    assert cognitive_ops.resolve_cognitive_mode("/reflect diseña una cache", "fast", "auto") == "reflect"

    # rStar AST-safe math verifier
    res = cognitive_ops.verify_safe_math("/calc (16 * 1024) / 8 + sqrt(144)")
    assert len(res) == 1
    assert res[0]["result"] == "2060"
    # Never evaluate dates as subtraction or unsafe code
    assert cognitive_ops.verify_safe_math("Fecha 2026-12-13") == []
    assert cognitive_ops.verify_safe_math("/calc __import__('os').system('id')") == []


def test_smallcode_repo_inspector_and_amem_consolidation(tmp_path: Path) -> None:
    # SmallCode compound read-only repo tool
    (tmp_path / "demo_engine.py").write_text("def compute_score(x):\n    return x * 42\n", encoding="utf-8")
    assert cognitive_ops.should_inspect_repo("Revisa demo_engine.py en este proyecto") is True
    ctx = cognitive_ops.inspect_repo_context(str(tmp_path), "Revisa demo_engine.py")
    assert ctx["used"] is True
    assert "demo_engine.py" in ctx["files_read"]
    assert "compute_score" in ctx["summary"]

    # A-MEM consolidation + Zettelkasten links + ACE rule recall
    dbp = tmp_path / "amem.db"
    db.init_db(dbp, default_cwd=str(tmp_path))
    e1 = db.upsert_knowledge_entry(
        {
            "id": "k1",
            "topic": "Hyprland VRR 200Hz CachyOS",
            "summary": "Configuración de monitor DP-2 a 200Hz con VRR=2 en Hyprland.",
            "sources": [{"title": "Hyprland Wiki", "url": "https://wiki.hypr.land"}],
            "tags": "hyprland,wayland,cachyos",
            "revisions": 1,
        },
        db_path=dbp,
    )
    e2 = db.upsert_knowledge_entry(
        {
            "id": "k2",
            "topic": "Regla ACE: Audio Realtek",
            "summary": "La salida de audio cableada siempre es Realtek; Logitech es solo micrófono.",
            "tags": "regla,ace",
            "revisions": 1,
        },
        db_path=dbp,
    )
    entries = db.list_knowledge_entries(db_path=dbp)
    match = cognitive_ops.find_similar_knowledge_entry(entries, "Hyprland VRR 200Hz CachyOS guía")
    assert match is not None and match["id"] == e1["id"]

    links = cognitive_ops.compute_knowledge_links(
        entries,
        topic="Monitor Hyprland Wayland CachyOS",
        summary="Ajustes de VRR 200Hz en Hyprland sobre CachyOS.",
        exclude_id="new1",
    )
    assert e1["topic"] in links

    # ACE rules get recalled automatically
    recalled = web_ops.recall_knowledge(entries, "algo completamente diferente")
    assert any(r["id"] == e2["id"] for r in recalled)


def test_supervisor_inbox_and_mcp_11_tools(tmp_path: Path) -> None:
    dbp = tmp_path / "sup.db"
    db.init_db(dbp, default_cwd=str(tmp_path))
    item = db.add_supervisor_inbox({"id": "in1", "project_id": "eter-swarm", "message": "@antigravity audita Fase 4"}, db_path=dbp)
    assert item["status"] == "pending"
    assert len(db.list_supervisor_inbox(only_pending=True, db_path=dbp)) == 1
    db.resolve_supervisor_inbox("in1", "Todo verificado por Antigravity.", db_path=dbp)
    assert db.list_supervisor_inbox(only_pending=True, db_path=dbp) == []

    # Verify MCP server exposes all 11 tools including UNIT-00 Antigravity Supervisor tools
    app_dir = Path(__file__).resolve().parent.parent
    proc = subprocess.Popen(
        [sys.executable, str(app_dir / "mcp_server.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdin and proc.stdout
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n")
        proc.stdin.flush()
        line = proc.stdout.readline()
        resp = json.loads(line)
        names = {t["name"] for t in resp["result"]["tools"]}
        assert "swarm_supervisor_reply" in names
        assert "swarm_inbox_read" in names
        assert "swarm_chat_read" in names
        assert "swarm_knowledge_add" in names
        assert len(names) == 11
    finally:
        proc.terminate()
        proc.wait(timeout=3)


def test_parse_chat_mentions_multi_agent_debate() -> None:
    import server

    slots_cfg = [
        {"id": 1, "name": "Astra Prime", "reserved": False},
        {"id": 2, "name": "Hoshimi UI", "reserved": True},
        {"id": 3, "name": "Silver Core", "reserved": False},
        {"id": 4, "name": "Stelle QA", "reserved": False},
        {"id": 5, "name": "Blade Runner", "reserved": False},
        {"id": 6, "name": "Fairy Local", "reserved": False},
    ]
    assert server.parse_chat_mentions("Hola @antigravity qué opinas?", slots_cfg) == [0]
    assert server.parse_chat_mentions("@fairy busca esto y @astra audita", slots_cfg) == [6, 1]
    assert server.parse_chat_mentions("@todos debatamos SQLite vs Postgres", slots_cfg) == [0, 1, 3, 4, 6]
    assert 2 not in server.parse_chat_mentions("@todos", slots_cfg)
    assert server.parse_chat_mentions("@hoshimi despierta", slots_cfg) == [2]
    assert server.parse_chat_mentions("Solo nota sin arroba", slots_cfg) == []
