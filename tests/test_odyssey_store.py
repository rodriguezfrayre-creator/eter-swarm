"""Odyssey tests using only synthetic data in a temporary SQLite database."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from zlib import compress, crc32

import pytest

import db
import odyssey_store as store


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "odyssey.sqlite")
    db.init_db(default_cwd=str(tmp_path))


def test_migration_and_future_default_messages(database):
    db.add_chat_message({"id": "old", "project_id": "alpha", "role": "user", "content": "Antes"})
    db.add_chat_message({"id": "other", "project_id": "beta", "role": "user", "content": "Otro"})
    store.init()
    thread = store.create("alpha", "Trabajo")
    store.init()
    db.add_chat_message({"id": "new", "project_id": "alpha", "role": "leader", "content": "Después"})
    result = store.threads("alpha")
    assert result["active"] == thread
    main, new = result["threads"]
    assert [(row["id"], row["title"], row["count"]) for row in (main, new)] == [
        ("main", "Principal", 1), (thread, "Trabajo", 1),
    ]
    assert all(row["created_at"] <= row["updated_at"] for row in (main, new))
    assert main["conversation_id"] != store.threads("beta")["threads"][0]["conversation_id"]
    assert store.threads("beta")["threads"][0]["count"] == 1
    assert store.active("beta") == "main"
    with pytest.raises(ValueError, match="El hilo no existe"):
        store.switch("beta", thread)
    store.switch("alpha", "main")
    assert store.active("alpha") == "main"


@pytest.fixture
def odyssey(database):
    store.init()


def test_fork_copies_entire_active_text_in_order(odyssey):
    source = store.create("alpha", "Origen")
    with db._conn() as con:
        con.executemany(
            """INSERT INTO chat_messages(
                   id, project_id, thread_id, role, content, created_at,
                   slot_id, model, images_json, sources_json, learned_id, cognitive_mode
               ) VALUES (?, 'alpha', ?, 'leader', ?, 10, 1, 'modelo', '[1]', '[2]', 'ref', 'HITL')""",
            [(f"msg-{i}", source, f"Texto {i}") for i in range(90)],
        )
        con.execute(
            """INSERT INTO attachments(
                   id, project_id, owner, upload_key, name, media_type, content,
                   expires_at, message_id, mission_id
               ) VALUES ('adj', 'alpha', 'owner', 'key', 'demo', 'text/plain',
                         x'41', 20, 'msg-0', 'mision')"""
        )
    db.save_flow("alpha", {"allow_write": True, "plan": {"state": "APPROVED"}})
    copy = store.create("alpha", "Copia", fork=True)
    assert store.active("alpha") == copy
    with db._conn() as con:
        rows = con.execute(
            "SELECT * FROM chat_messages WHERE thread_id = ? ORDER BY created_at, rowid", (copy,)
        ).fetchall()
        assert con.execute("SELECT message_id FROM attachments").fetchall()[0][0] == "msg-0"
        assert con.execute("SELECT count(*) FROM attachments").fetchone()[0] == 1
        assert con.execute("SELECT count(*) FROM runs").fetchone()[0] == 0
    assert [row["content"] for row in rows] == [f"Texto {i}" for i in range(90)]
    assert len({row["id"] for row in rows}) == 90
    assert all(row["role"] == "leader" and row["created_at"] == 10 for row in rows)
    for row in rows:
        assert not row["id"].startswith("msg-")
        assert row["images_json"] == row["sources_json"] == "[]"
        assert row["model"] == row["learned_id"] == row["cognitive_mode"] == ""
        assert row["slot_id"] is None
    assert db.load_flows() == {"alpha": {"allow_write": True, "plan": {"state": "APPROVED"}}}


def test_failed_fork_rolls_back_thread_and_active_state(odyssey):
    db.add_chat_message({"id": "source", "project_id": "alpha", "role": "user", "content": "Texto"})
    with db._conn() as con:
        con.execute(
            """CREATE TRIGGER reject_fork BEFORE INSERT ON chat_messages
               WHEN NEW.thread_id != 'main' BEGIN SELECT RAISE(ABORT, 'fallo simulado'); END"""
        )
    with pytest.raises(sqlite3.IntegrityError, match="fallo simulado"):
        store.create("alpha", "Copia", fork=True)
    assert store.active("alpha") == "main"
    assert [row["id"] for row in store.threads("alpha")["threads"]] == ["main"]


def test_library_filters_relevant_context_and_isolates_projects(odyssey, monkeypatch):
    monkeypatch.setattr(store.time, "time", lambda: 10)
    memory = store.add("alpha", "memory", "Compilación", "Usar configuración local.")
    skill = store.add("alpha", "skill", "Hábitos", "  Pasos de compilacion.\n")
    unrelated = store.add("alpha", "memory", "Cocina", "Receta de pan.")
    note = store.add("alpha", "note", "Compilación", "Nota excluida.")
    report = store.add("alpha", "report", "Compilación", "Reporte excluido.")
    private = store.add(" alpha ", "memory", "Compilación", "Otro proyecto.")
    store.remove("alpha", private)
    rows = store.items("alpha")
    assert [row["id"] for row in rows] == [report, note, unrelated, skill, memory]
    assert rows[3] == {
        "id": skill, "kind": "skill", "title": "Hábitos",
        "body": "  Pasos de compilacion.\n", "created_at": 10,
    }
    assert [row["id"] for row in store.items(" alpha ")] == [private]
    assert store.context("alpha", "la compilación") == (
        "Recuerdo · Compilación\nUsar configuración local.\n\n"
        "Skill · Hábitos\n  Pasos de compilacion.\n"
    )
    assert store.context("alpha", "") == store.context("alpha", "navegador") == ""
    store.remove("alpha", memory)
    assert "Recuerdo" not in store.context("alpha", "compilacion")
    store.add("alpha", "memory", "Compilación", "á" * 3000)
    assert len(store.context("alpha", "compilación")) == 2500


def test_due_claims_once_across_concurrent_workers_and_projects(odyssey):
    once = store.schedule("alpha", "Una vez", "reminder", 100, "once")
    daily = store.schedule("alpha", "Diaria", "status", 100.5, "daily")
    weekly = store.schedule("beta", "Semanal", "status", 100, "weekly")
    future = store.schedule("beta", "Futura", "reminder", 999999, "once")
    store.unschedule("alpha", future)
    now = 100 + 3 * 86400 + 5
    barrier = Barrier(4)

    def claim():
        barrier.wait(timeout=5)
        return store.claim_due(now)

    with ThreadPoolExecutor(max_workers=4) as pool:
        claims = [pool.submit(claim) for _ in range(4)]
        batches = [claim.result(timeout=10) for claim in claims]
    assert sum(bool(batch) for batch in batches) == 1
    due = next(batch for batch in batches if batch)
    assert due == [
        {"project_id": "alpha", "id": once, "title": "Una vez", "kind": "reminder",
         "at": 100, "repeat": "once"},
        {"project_id": "beta", "id": weekly, "title": "Semanal", "kind": "status",
         "at": 100, "repeat": "weekly"},
        {"project_id": "alpha", "id": daily, "title": "Diaria", "kind": "status",
         "at": 100.5, "repeat": "daily"},
    ]
    assert store.schedules("alpha") == [
        {"id": daily, "title": "Diaria", "kind": "status", "at": 100.5 + 4 * 86400, "repeat": "daily"}
    ]
    assert [row["at"] for row in store.schedules("beta")] == [100 + 604800, 999999]
    assert store.claim_due(now) == []
    assert [row["id"] for row in store.claim_due(100.5 + 4 * 86400)] == [daily]
    store.unschedule("beta", future)
    assert [row["id"] for row in store.schedules("beta")] == [weekly]


def _png_chunk(kind, data):
    payload = kind + data
    return len(data).to_bytes(4, "big") + payload + crc32(payload).to_bytes(4, "big")


def test_gallery_retention_and_binary_retrieval_are_project_scoped(odyssey):
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", b"\x00\x00\x00\x01" * 2 + b"\x08\x00\x00\x00\x00")
        + _png_chunk(b"IDAT", compress(b"\x00\x7f"))
        + _png_chunk(b"IEND", b"")
    )
    other = store.save_image("beta", "Ajena", png)
    first = store.save_image("alpha", "Más antigua", png)
    for number in range(20):
        latest = store.save_image("alpha", f"Captura {number}", png)
    rows = store.gallery("alpha")
    assert len(rows) == 20
    assert set(rows[0]) == {"id", "title", "created_at"}
    assert rows[0]["id"] == latest and rows[0]["title"] == "Captura 19"
    assert store.image("alpha", latest) == png
    for missing in (first, other):
        with pytest.raises(ValueError, match="La imagen no existe"):
            store.image("alpha", missing)
    store.delete_image("alpha", other)
    assert store.image("beta", other) == png
    store.delete_image("alpha", latest)
    assert len(store.gallery("alpha")) == 19
    for invalid in (png[:-1], png[:-1] + b"\x00", png + b"x" * (5 * 1024 * 1024)):
        with pytest.raises(ValueError, match="PNG válido"):
            store.save_image("alpha", "Inválida", invalid)


@pytest.mark.parametrize(("operation", "args", "message"), [
    (store.active, (" ",), "proyecto"),
    (store.create, ("alpha", " ", False), "título"),
    (store.create, ("alpha", "Copia", 1), "booleana"),
    (store.add, ("alpha", [], "Título", "Texto"), "tipo"),
    (store.add, ("alpha", "memory", "Título", ""), "contenido"),
    (store.schedule, ("alpha", "Fecha", "status", True, "once"), "segundos Unix"),
    (store.schedule, ("alpha", "Fecha", "status", 100, "monthly"), "repetición"),
    (store.claim_due, (float("nan"),), "segundos Unix"),
])
def test_invalid_input_reports_spanish_error(odyssey, operation, args, message):
    with pytest.raises(ValueError, match=message):
        operation(*args)
