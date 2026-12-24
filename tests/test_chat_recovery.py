"""Conversation migration and archive recovery with isolated SQLite databases."""
import sqlite3

import chat_recovery
import db
import odyssey_store as store


def test_legacy_backup_import_is_idempotent_and_preserves_live_state(tmp_path, monkeypatch):
    current = tmp_path / "current.db"
    backup = tmp_path / "snapshot.db"
    monkeypatch.setattr(db, "DB_PATH", current)
    db.init_db()
    pid = db.DEFAULT_PROJECT_ID
    with sqlite3.connect(backup) as con:
        con.execute("""CREATE TABLE chat_messages(id TEXT PRIMARY KEY, project_id TEXT,
                    role TEXT, content TEXT, created_at REAL)""")
        con.executemany("INSERT INTO chat_messages VALUES (?,?,?,?,?)", [
            ("existing", pid, "user", "Original", 1),
            ("missing", pid, "leader", "Disponible en copia", 2),
            ("foreign", "deleted-project", "user", "Otro proyecto", 3),
        ])
        con.execute("CREATE TABLE chat_deliveries(message_id TEXT,name TEXT,content BLOB)")
        con.execute("INSERT INTO chat_deliveries VALUES ('missing','informe.txt',x'41')")
    before = backup.read_bytes()
    active = store.create(pid, "Trabajo actual")
    db.add_chat_message({"id": "existing", "project_id": pid, "role": "user", "content": "Actual"})
    db.save_flow(pid, {"state": "WAITING_APPROVAL"})

    assert chat_recovery.recover_backups([backup]) == 1
    store.init()
    assert chat_recovery.recover_backups([backup]) == 0
    assert backup.read_bytes() == before
    assert store.active(pid) == active
    assert db.read_flow(pid) == {"state": "WAITING_APPROVAL"}
    assert [row["content"] for row in db.list_chat_messages(pid)] == ["Actual"]
    archive, = [thread for thread in store.threads(pid)["threads"] if thread["recovered"]]
    assert (archive["created_at"], archive["updated_at"]) == (1, 2)
    messages = db.list_chat_messages(pid, thread_id=archive["id"])
    assert [row["content"] for row in messages] == ["Original", "Disponible en copia"]
    assert messages[-1]["deliveries"][0]["name"] == "informe.txt"
    assert db.list_chat_messages("deleted-project", thread_id=archive["id"]) == []


def test_migration_lists_unregistered_threads_without_changing_messages(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "db")
    db.init_db()
    pid = db.DEFAULT_PROJECT_ID
    db.add_chat_message({"id": "orphan", "project_id": pid, "thread_id": "orphan-thread",
                             "role": "leader", "content": "Guardado", "created_at": 42})
    store.init()
    original = store.threads(pid)
    store.init()
    assert store.threads(pid) == original
    store.switch(pid, "orphan-thread")
    assert [row["id"] for row in db.list_chat_messages(pid)] == ["orphan"]
