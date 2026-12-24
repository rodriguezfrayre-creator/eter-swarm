"""Recover Studio transcripts from local SQLite snapshots without restoring execution state."""
import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import db


def recover_backups(paths, db_path=None):
    """Import newest snapshots first. Archive a transcript only if it adds missing messages."""
    imported = 0
    for path in paths:
        source_path = Path(path).resolve()
        if source_path == (db_path or db.DB_PATH).resolve():
            continue
        with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source:
            source.row_factory = sqlite3.Row
            source.execute("BEGIN")
            tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "chat_messages" not in tables:
                continue
            groups = {}
            for row in source.execute("SELECT * FROM chat_messages ORDER BY created_at, rowid"):
                message = dict(row)
                key = (message.get("project_id") or db.DEFAULT_PROJECT_ID, message.get("thread_id") or "main")
                groups.setdefault(key, []).append(message)
            titles = {}
            if "odyssey_threads" in tables:
                titles = {(row["project_id"], row["id"]): row["title"]
                          for row in source.execute("SELECT project_id,id,title FROM odyssey_threads")}
            stamp = datetime.fromtimestamp(path.stat().st_mtime, UTC).strftime("%Y-%m-%d %H:%M UTC")

            with db._conn(db_path) as con:
                con.execute("BEGIN IMMEDIATE")
                con.execute("""CREATE TABLE IF NOT EXISTS chat_recovered_messages (
                            project_id TEXT NOT NULL, message_id TEXT NOT NULL,
                            PRIMARY KEY(project_id, message_id))""")
                projects = {row[0] for row in con.execute("SELECT id FROM projects")}
                for (pid, tid), messages in groups.items():
                    if pid not in projects:
                        continue
                    known = {row[0] for row in con.execute(
                        "SELECT id FROM chat_messages WHERE project_id=? UNION ALL "
                        "SELECT message_id FROM chat_recovered_messages WHERE project_id=?", (pid, pid)
                    )}
                    if all(message["id"] in known for message in messages):
                        continue
                    archive = uuid.uuid4().hex
                    title = titles.get((pid, tid), "Principal" if tid == "main" else "Chat")
                    con.execute(
                        "INSERT INTO odyssey_threads(project_id,id,title,created_at,recovered) VALUES (?,?,?,?,1)",
                        (pid, archive, f"Recuperado · {title} · {stamp}", messages[0]["created_at"]),
                    )
                    for message in messages:
                        _copy_message(con, source, tables, pid, archive, message)
                    imported += 1
    return imported


def _copy_message(con, source, tables, pid, archive, old):
    message_id = uuid.uuid4().hex
    con.execute(
        """INSERT INTO chat_messages
           (id,project_id,thread_id,role,slot_id,model,effort,content,created_at,
            sources_json,images_json,learned_id,cognitive_mode)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (message_id, pid, archive, old["role"], old.get("slot_id"), old.get("model", ""),
         old.get("effort", ""), old["content"], old["created_at"], old.get("sources_json", "[]"),
         old.get("images_json", "[]"), old.get("learned_id", ""), old.get("cognitive_mode", "")),
    )
    con.execute("INSERT OR IGNORE INTO chat_recovered_messages VALUES (?,?)", (pid, old["id"]))
    if "chat_deliveries" in tables:
        for row in source.execute("SELECT name,content FROM chat_deliveries WHERE message_id=?", (old["id"],)):
            con.execute("INSERT INTO chat_deliveries VALUES (?,?,?,?)", (uuid.uuid4().hex, message_id, *row))
    if "attachments" in tables:
        for row in source.execute("SELECT * FROM attachments WHERE project_id=? AND message_id=?", (pid, old["id"])):
            key = uuid.uuid4().hex
            con.execute(
                """INSERT INTO attachments
                   (id,project_id,owner,upload_key,name,media_type,content,expires_at,message_id,mission_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (key, pid, row["owner"], key, row["name"], row["media_type"], row["content"],
                 row["expires_at"], message_id, archive),
            )
