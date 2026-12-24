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


def test_archived_supervisor_inbox_and_mcp_read_access(tmp_path: Path) -> None:
    dbp = tmp_path / "sup.db"
    db.init_db(dbp, default_cwd=str(tmp_path))
    item = db.add_supervisor_inbox({"id": "in1", "project_id": "eter-swarm", "message": "@antigravity audita Fase 4"}, db_path=dbp)
    assert item["status"] == "pending"
    assert len(db.list_supervisor_inbox(only_pending=True, db_path=dbp)) == 1
    db.resolve_supervisor_inbox("in1", "Todo verificado por Antigravity.", db_path=dbp)
    assert db.list_supervisor_inbox(only_pending=True, db_path=dbp) == []

    # Keep history readable without alternate launch routes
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
        assert "swarm_supervisor_reply" not in names
        assert "swarm_inbox_read" in names
        assert "swarm_chat_read" in names
        assert "swarm_knowledge_add" in names
        assert not {"swarm_dispatch", "swarm_pipeline", "swarm_run_dag"} & names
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


def test_custom_branding_handles_quota_and_chat_images(tmp_path: Path, monkeypatch) -> None:
    import server

    # Custom supervisor_handle + custom slot handle routing
    slots_cfg = [
        {"id": 1, "name": "Orion Lead", "handle": "orion", "reserved": False},
        {"id": 2, "name": "Hoshimi UI", "handle": "hoshimi", "reserved": True},
        {"id": 6, "name": "Local Bot", "handle": "mi_bot", "reserved": False},
    ]
    branding = {"supervisor_name": "Jefe", "supervisor_handle": "jefe"}
    assert server.parse_chat_mentions("Hey @jefe y @orion revisen @mi_bot", slots_cfg, branding=branding) == [0, 1, 6]

    # DB persistence for chat_messages.images and supervisor_inbox.images
    dbp = tmp_path / "img.db"
    db.init_db(dbp, default_cwd=str(tmp_path))
    m = db.add_chat_message(
        {
            "id": "m_img",
            "project_id": "eter-swarm",
            "role": "user",
            "content": "Mira esta captura",
            "images": ["/tmp/test_a.png", "/tmp/test_b.webp"],
        },
        db_path=dbp,
    )
    assert m["images"] == ["/tmp/test_a.png", "/tmp/test_b.webp"]
    listed = db.list_chat_messages("eter-swarm", db_path=dbp)
    assert listed[0]["images"] == ["/tmp/test_a.png", "/tmp/test_b.webp"]

    inbox_item = db.add_supervisor_inbox(
        {"id": "in_img", "project_id": "eter-swarm", "message": "@jefe revisa", "images": ["/tmp/test_a.png"]},
        db_path=dbp,
    )
    assert inbox_item["images"] == ["/tmp/test_a.png"]
    assert db.list_supervisor_inbox(only_pending=True, db_path=dbp)[0]["images"] == ["/tmp/test_a.png"]

    # Quota reader: Ollama unlimited + Codex session JSONL parsing
    q_local = server.read_slot_quota({"id": 6, "provider": "ollama"})
    assert q_local["available"] is True and q_local["unlimited"] is True

    fake_profiles = tmp_path / "profiles"
    sess_dir = fake_profiles / "slot-1" / "sessions" / "2026" / "12" / "13"
    sess_dir.mkdir(parents=True)
    (sess_dir / "rollout.jsonl").write_text(
        json.dumps({"payload": {"rate_limits": {"primary": {"used_percent": 32.0}, "secondary": {"used_percent": 15.0}}}}) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "PROFILES_DIR", fake_profiles)
    server._QUOTA_CACHE.clear()
    q_cloud = server.read_slot_quota({"id": 1, "provider": "codex"})
    assert q_cloud["available"] is True
    assert q_cloud["primary_free"] == 68.0
    assert q_cloud["secondary_free"] == 85.0


def test_fairy_pdf_library_fts5_and_local_tools(tmp_path: Path) -> None:
    import ollama_ops
    import pdf_ops

    # 1. Local read-only agent tools (sandboxed inside cwd)
    (tmp_path / "app.py").write_text("def greet_user(name):\n    return f'Hola {name}'\n", encoding="utf-8")
    ls_out = ollama_ops.execute_fairy_tool("list_files", {}, str(tmp_path))
    assert "app.py" in ls_out
    rd_out = ollama_ops.execute_fairy_tool("read_file", {"path": "app.py", "start_line": 1, "end_line": 5}, str(tmp_path))
    assert "1: def greet_user" in rd_out
    gp_out = ollama_ops.execute_fairy_tool("grep_code", {"query": "greet_user"}, str(tmp_path))
    assert "app.py:1:" in gp_out
    # Path traversal blocked
    esc_out = ollama_ops.execute_fairy_tool("read_file", {"path": "../../etc/passwd"}, str(tmp_path))
    assert "no encontrado" in esc_out.lower()

    # 2. Artisanal Library extraction, chunking, FTS5 search & delete
    sample_md = tmp_path / "manual_hyprland.md"
    sample_md.write_text(
        "# Monitor 200Hz\nPara activar VRR en Hyprland usa `misc { vrr = 2 }` en general.lua.\n\n"
        "# Audio\nSalida cableada Realtek configurada con EasyEffects.\n",
        encoding="utf-8",
    )
    pages = pdf_ops.extract_pages(sample_md)
    chunks = pdf_ops.chunk_pages(pages)
    assert len(pages) == 1 and len(chunks) >= 1

    dbp = tmp_path / "lib.db"
    db.init_db(dbp, default_cwd=str(tmp_path))
    doc = db.add_library_doc(
        {"id": "doc-1", "name": "manual_hyprland.md", "file_path": str(sample_md), "pages": len(pages), "size_bytes": 120},
        chunks,
        db_path=dbp,
    )
    assert doc["chunks"] == len(chunks)
    hits = db.search_library_chunks("Como activar VRR 200Hz en Hyprland", limit=3, db_path=dbp)
    assert len(hits) >= 1 and hits[0]["doc_name"] == "manual_hyprland.md"
    ctx = pdf_ops.format_library_context(hits)
    assert "[manual_hyprland.md · p.1]" in ctx
    db.delete_library_doc("doc-1", db_path=dbp)
    assert db.list_library_docs(db_path=dbp) == []


def test_opencode_go_cmd_event_parser_and_mentions() -> None:
    import opencode_ops
    import server

    cmd = opencode_ops.build_opencode_cmd(
        model="opencode-go/deepseek-v4-pro",
        prompt="Hola",
        session_id="ses_abc123",
    )
    assert "--format" in cmd and "json" in cmd and "--auto" in cmd
    assert "--model" in cmd and "opencode-go/deepseek-v4-pro" in cmd
    assert "--session" in cmd and "ses_abc123" in cmd

    ev_text = opencode_ops.parse_opencode_event(
        {"type": "text", "sessionID": "ses_xyz", "part": {"type": "text", "text": "OK listo"}}
    )
    assert ev_text["session_id"] == "ses_xyz"
    assert ev_text["kind"] == "assistant" and ev_text["text"] == "OK listo"

    ev_fin = opencode_ops.parse_opencode_event(
        {"type": "step_finish", "sessionID": "ses_xyz", "part": {"tokens": {"input": 120, "output": 30}}}
    )
    assert ev_fin["usage"] == {"input_tokens": 120, "output_tokens": 30}

    slots_cfg = [
        {"id": 1, "name": "Astra Prime", "handle": "astra", "reserved": False},
        {"id": 6, "name": "Fairy Local", "handle": "fairy", "reserved": False},
        {"id": 7, "name": "OpenCode Go", "handle": "opencode", "reserved": False},
    ]
    assert server.parse_chat_mentions("Pide opinión a @opencode y @go", slots_cfg) == [7]
    assert 7 in server.parse_chat_mentions("@todos revisen", slots_cfg)

    # Real OpenCode Go SQLite usage window computation
    import sqlite3
    import tempfile
    import time as _t

    with tempfile.TemporaryDirectory() as td:
        oc_db = Path(td) / "opencode.db"
        con = sqlite3.connect(oc_db)
        con.execute("CREATE TABLE session_message (id TEXT, type TEXT, time_created REAL, data TEXT)")
        now_ms = _t.time() * 1000.0
        con.execute(
            "INSERT INTO session_message VALUES (?, ?, ?, ?)",
            (
                "m1",
                "assistant",
                now_ms - 60000,
                json.dumps({
                    "model": {"id": "deepseek-v4-pro", "providerID": "opencode-go"},
                    "cost": 3.0,
                    "tokens": {"input": 5000, "output": 1000, "reasoning": 200},
                }),
            ),
        )
        con.commit()
        con.close()
        u = opencode_ops.read_opencode_go_usage(monthly_budget_usd=60.0, db_path=oc_db)
        assert u["limits"]["five_hour_usd"] == 12.0
        assert u["totals"]["cost_5h"] == 3.0
        assert u["totals"]["free_5h_pct"] == 75.0
        assert u["totals"]["free_7d_pct"] == 90.0
        assert u["totals"]["free_30d_pct"] == 95.0
