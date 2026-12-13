"""Phase 3 tests: Odysseus Studio Chat persistence, App Preview local lifecycle, and Theme Studio."""
from __future__ import annotations

import time
import urllib.request
from pathlib import Path

import db
import preview_ops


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
            except Exception:
                time.sleep(0.15)
        assert "Hola Preview" in body
        assert 5 in pm.status_all()
    finally:
        pm.stop_all()
    assert 5 not in pm.status_all()
