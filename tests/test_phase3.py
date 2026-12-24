"""Phase 3 tests: Studio Chat persistence, App Preview local lifecycle, and Theme Studio."""
from __future__ import annotations

import time
import urllib.request
from pathlib import Path

import db
import preview_ops
import web_ops


def test_chat_messages_persistence_and_clear(tmp_path: Path) -> None:
    dbp = tmp_path / "chat.db"
    db.init_db(dbp, default_cwd=str(tmp_path))

    db.add_chat_message(
        {"id": "m1", "project_id": "eter-swarm", "role": "user", "content": "¿Qué arquitectura usamos?"},
        db_path=dbp,
    )
    db.add_chat_message(
        {"id": "m2", "project_id": "eter-swarm", "role": "assistant", "slot_id": 6, "model": "qwen3.5:4b-q8_0", "content": "FastAPI + SQLite + Markdown."},
        db_path=dbp,
    )
    msgs = db.list_chat_messages("eter-swarm", db_path=dbp)
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user"
    assert msgs[1]["slot_id"] == 6

    db.clear_chat_messages("eter-swarm", db_path=dbp)
    assert db.list_chat_messages("eter-swarm", db_path=dbp) == []


def test_preview_manager_start_serve_and_stop(tmp_path: Path) -> None:
    site = tmp_path / "static"
    site.mkdir()
    (site / "index.html").write_text("<h1>Hola Preview</h1>", encoding="utf-8")

    pm = preview_ops.PreviewManager()
    info = pm.start(5, str(tmp_path))
    try:
        assert info["running"] is True
        assert info["url"] == "http://127.0.0.1:8105"
        # Wait briefly for http.server to bind
        body = ""
        for _ in range(15):
            try:
                with urllib.request.urlopen(info["url"], timeout=1.5) as resp:
                    body = resp.read().decode("utf-8")
                    break
            except (OSError, UnicodeError):
                time.sleep(0.15)
        assert "Hola Preview" in body
        assert 5 in pm.status_all()
    finally:
        pm.stop_all()
    assert 5 not in pm.status_all()


def test_fairy_web_triggers_and_knowledge_persistence(tmp_path: Path) -> None:
    # Smart auto web search trigger detection
    do_s, q, learn = web_ops.should_search_web("Hola Fairy", web_mode="auto")
    assert do_s is False and learn is False

    do_s, q, learn = web_ops.should_search_web("Busca la última versión de Hyprland 2026", web_mode="auto")
    assert do_s is True and "Hyprland" in q

    do_s, q, learn = web_ops.should_search_web("/aprender CachyOS scx_lavd", web_mode="off")
    assert do_s is True and learn is True and "CachyOS" in q

    do_s, q, learn = web_ops.should_search_web("Resume esto", web_mode="always")
    assert do_s is True

    # SQLite knowledge base + Markdown sync + relevance recall
    dbp = tmp_path / "knowledge.db"
    db.init_db(dbp, default_cwd=str(tmp_path))
    entry = db.upsert_knowledge_entry(
        {
            "id": "k1",
            "topic": "Hyprland 0.50",
            "summary": "Hyprland añadió mejoras de VRR y gestión de memoria Wayland.",
            "sources": [{"title": "Hyprland Releases", "url": "https://github.com/hyprwm/Hyprland/releases"}],
            "tags": "hyprland,wayland",
            "origin": "auto-web",
        },
        db_path=dbp,
    )
    assert entry["id"] == "k1"
    all_entries = db.list_knowledge_entries(db_path=dbp)
    assert len(all_entries) == 1
    assert all_entries[0]["sources"][0]["title"] == "Hyprland Releases"

    recalled = web_ops.recall_knowledge(all_entries, "¿Qué mejoras tiene Hyprland en VRR?")
    assert len(recalled) == 1 and recalled[0]["id"] == "k1"

    grounding = web_ops.format_fairy_grounding(recalled, all_entries[0]["sources"])
    assert "CONOCIMIENTO ACTUALIZADO DE FAIRY" in grounding
    assert "[1] Hyprland Releases" in grounding

    md_path = tmp_path / "KNOWLEDGE.md"
    web_ops.sync_knowledge_markdown(all_entries, md_path)
    md_text = md_path.read_text(encoding="utf-8")
    assert "## Hyprland 0.50" in md_text

    # Chat message with sources + learned_id
    db.add_chat_message(
        {
            "id": "m_web",
            "project_id": "eter-swarm",
            "role": "assistant",
            "slot_id": 6,
            "model": "qwen3.5:4b-q8_0",
            "content": "Dato actualizado [1].",
            "sources": all_entries[0]["sources"],
            "learned_id": "k1",
        },
        db_path=dbp,
    )
    msgs = db.list_chat_messages("eter-swarm", db_path=dbp)
    assert msgs[0]["sources"][0]["url"] == "https://github.com/hyprwm/Hyprland/releases"
    assert msgs[0]["learned_id"] == "k1"

    db.delete_knowledge_entry("k1", db_path=dbp)
    assert db.list_knowledge_entries(db_path=dbp) == []
