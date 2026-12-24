"""Project-scoped Odyssey storage. Run init() after db.init_db()."""

import json
import math
import re
import time
import unicodedata
from contextlib import contextmanager
from uuid import NAMESPACE_URL, uuid4, uuid5
from zlib import crc32

import db

_ITEM_KINDS = {"memory", "skill", "note", "report"}
_SCHEDULE_KINDS = {"reminder", "status"}
_REPEAT_SECONDS = {"once": 0, "daily": 86400, "weekly": 604800}
_CONTEXT_LIMIT = 2500
_MAX_PNG_BYTES = 5 * 1024 * 1024
_GALLERY_LIMIT = 20
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_STOP_WORDS = {
    "al",
    "con",
    "de",
    "del",
    "el",
    "en",
    "es",
    "la",
    "las",
    "lo",
    "los",
    "para",
    "por",
    "que",
    "se",
    "un",
    "una",
    "and",
    "for",
    "of",
    "the",
    "to",
    "with",
}


@contextmanager
def _write_transaction(db_path=None):
    # Reserve the write lock before reading state that this operation will update.
    with db._conn(db_path or db.DB_PATH) as con:
        con.execute("BEGIN IMMEDIATE")
        yield con


def init(db_path=None):
    """Install or migrate the additional schema in one transaction."""
    with _write_transaction(db_path) as con:
        columns = {
            row["name"] for row in con.execute("PRAGMA table_info(chat_messages)")
        }
        if "thread_id" not in columns:
            con.execute(
                "ALTER TABLE chat_messages ADD COLUMN thread_id TEXT NOT NULL DEFAULT 'main'"
            )
        for ddl in (
            """CREATE INDEX IF NOT EXISTS odyssey_chat_thread
               ON chat_messages(project_id, thread_id, created_at)""",
            """CREATE TABLE IF NOT EXISTS odyssey_threads (
                   project_id TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL,
                   PRIMARY KEY (project_id, id)
               )""",
            """CREATE TABLE IF NOT EXISTS odyssey_active (
                   project_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL
               )""",
            """CREATE TABLE IF NOT EXISTS odyssey_finished (
                   project_id TEXT NOT NULL, thread_id TEXT NOT NULL, data TEXT NOT NULL,
                   PRIMARY KEY(project_id,thread_id)
               )""",
            """CREATE TABLE IF NOT EXISTS odyssey_items (
                   project_id TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL,
                   title TEXT NOT NULL, body TEXT NOT NULL, created_at REAL NOT NULL,
                   PRIMARY KEY (project_id, id)
               )""",
            """CREATE TABLE IF NOT EXISTS odyssey_schedules (
                   project_id TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL,
                   kind TEXT NOT NULL, at REAL NOT NULL, repeat TEXT NOT NULL,
                   PRIMARY KEY (project_id, id)
               )""",
            """CREATE INDEX IF NOT EXISTS odyssey_schedule_due
               ON odyssey_schedules(at)""",
            """CREATE TABLE IF NOT EXISTS odyssey_gallery (
                   project_id TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL,
                   created_at REAL NOT NULL, png BLOB NOT NULL,
                   PRIMARY KEY (project_id, id)
               )""",
        ):
            con.execute(ddl)

        columns = {row["name"] for row in con.execute("PRAGMA table_info(odyssey_threads)")}
        if "created_at" not in columns:
            con.execute("ALTER TABLE odyssey_threads ADD COLUMN created_at REAL")
        if "agent_id" not in columns:
            con.execute("ALTER TABLE odyssey_threads ADD COLUMN agent_id INTEGER")
        con.execute("""CREATE TABLE IF NOT EXISTS minion_routines (
            id TEXT PRIMARY KEY, agent_id INTEGER NOT NULL, title TEXT NOT NULL,
            prompt TEXT NOT NULL, kind TEXT NOT NULL, repeat TEXT NOT NULL,
            at REAL NOT NULL, zone TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
            thread_id TEXT NOT NULL UNIQUE, last_at REAL, status TEXT NOT NULL DEFAULT 'pending'
        )""")
        con.execute("CREATE INDEX IF NOT EXISTS minion_due ON minion_routines(enabled,at)")
        if "recovered" not in columns:
            con.execute("ALTER TABLE odyssey_threads ADD COLUMN recovered INTEGER NOT NULL DEFAULT 0")
        con.execute(
            """INSERT OR IGNORE INTO odyssey_threads(project_id, id, title)
               SELECT project_id, thread_id, 'Chat recuperado'
               FROM (
                   SELECT project_id, thread_id FROM chat_messages
                   UNION SELECT project_id, thread_id FROM odyssey_finished
                   UNION SELECT project_id, thread_id FROM odyssey_active
               )
               WHERE project_id IS NOT NULL AND thread_id NOT IN ('', 'main')"""
        )
        con.execute(
            """UPDATE odyssey_threads AS t SET created_at = COALESCE(
                   (SELECT min(created_at) FROM chat_messages
                    WHERE project_id=t.project_id AND thread_id=t.id),
                   (SELECT created_at FROM projects WHERE id=t.project_id), ?
               ) WHERE created_at IS NULL""",
            (time.time(),),
        )


def _text(value, field):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"El campo {field} debe contener texto válido.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"El campo {field} debe contener texto válido.") from None
    return value


def _choice(value, allowed, field):
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"El campo {field} no es válido.")
    return value


def _timestamp(value):
    # Keep Unix seconds within a range with subsecond precision in SQLite REAL.
    if type(value) not in (int, float) or not -(2**51) < value < 2**51:
        raise ValueError("La fecha debe expresarse en segundos Unix válidos.")
    return value


def _active(con, pid):
    row = con.execute(
        "SELECT thread_id FROM odyssey_active WHERE project_id = ?", (pid,)
    ).fetchone()
    return row["thread_id"] if row else "main"


def active(pid):
    pid = _text(pid, "proyecto")
    with db._conn() as con:
        return _active(con, pid)


def threads(pid, thread_id=None, *, agent_id=None):
    pid = _text(pid, "proyecto")
    with db._conn() as con:
        rows = con.execute(
            """WITH project_threads AS (
                   SELECT 'main' AS id, 'Principal' AS title, 0 AS position,
                          NULL AS created_at, 0 AS recovered, NULL AS agent_id
                   UNION ALL
                   SELECT id, title, rowid, created_at, recovered, agent_id FROM odyssey_threads
                   WHERE project_id = :pid AND id != 'main'
               )
               SELECT t.id, t.title, t.recovered, t.agent_id, count(m.id) AS count,
                   COALESCE(t.created_at, min(m.created_at),
                            (SELECT created_at FROM projects WHERE id = :pid)) AS created_at,
                   max(COALESCE(t.created_at, max(m.created_at)),
                       COALESCE(max(m.created_at), t.created_at)) AS updated_at
               FROM project_threads t LEFT JOIN chat_messages m
                  ON m.project_id = :pid AND m.thread_id = t.id
               WHERE (:tid IS NULL OR t.id = :tid) AND (:sid IS NULL OR t.agent_id = :sid)
               GROUP BY t.id, t.title, t.position, t.created_at, t.recovered ORDER BY t.position""",
            {"pid": pid, "tid": thread_id, "sid": agent_id},
        ).fetchall()
        selected = _active(con, pid)
    result = []
    for row in rows:
        item = dict(row)
        if item["updated_at"] is None:
            item["updated_at"] = item["created_at"]
        item["conversation_id"] = uuid5(NAMESPACE_URL, f"eter-swarm:{pid}:main").hex if row["id"] == "main" else row["id"]
        result.append(item)
    return {"active": selected, "threads": result}


def thread_agent(pid, tid):
    with db._conn() as con:
        row = con.execute("SELECT agent_id FROM odyssey_threads WHERE project_id=? AND id=?",
                          (pid, tid)).fetchone()
        return row[0] if row else None


def active_title(pid):
    with db._conn() as con:
        row = con.execute(
            "SELECT t.title FROM odyssey_threads t JOIN odyssey_active a "
            "ON a.thread_id=t.id AND a.project_id=t.project_id WHERE t.project_id=?",
            (pid,),
        ).fetchone()
        return row[0] if row else ""


def is_recovered(pid, thread_id):
    with db._conn() as con:
        row = con.execute(
            "SELECT recovered FROM odyssey_threads WHERE project_id=? AND id=?", (pid, thread_id)
        ).fetchone()
        return bool(row and row["recovered"])


def _set_active(con, pid, thread_id):
    old = _active(con, pid)
    if old == thread_id:
        return
    # Move completed summaries with the current thread. Never restore an approval.
    existing = con.execute(
        "SELECT data FROM orchestration WHERE project_id=?", (pid,)
    ).fetchone()
    if existing:
        flow = json.loads(existing[0])
        if flow.get("state") in ("COMPLETED", "IDLE") and not flow.get("busy"):
            flow.update(approved=None, roles={}, cwd="")
            flow.pop("plan_fingerprint", None)
            for t in (flow.get("plan") or {}).get("tasks", []):
                t["output"] = None
            con.execute(
                "INSERT OR REPLACE INTO odyssey_finished VALUES (?,?,?)",
                (pid, old, json.dumps(flow)),
            )
            con.execute("DELETE FROM orchestration WHERE project_id=?", (pid,))
        elif flow.get("state"):
            raise ValueError("Hay una misión activa en el hilo.")
    saved = con.execute(
        "SELECT data FROM odyssey_finished WHERE project_id=? AND thread_id=?",
        (pid, thread_id),
    ).fetchone()
    if saved:
        restored = json.loads(saved[0])
        if restored.get("state") in ("COMPLETED", "IDLE") and not restored.get("busy"):
            restored["approved"] = None
            db._write_flow(con, pid, restored)
        con.execute(
            "DELETE FROM odyssey_finished WHERE project_id=? AND thread_id=?",
            (pid, thread_id),
        )
    con.execute(
        """INSERT INTO odyssey_active(project_id, thread_id) VALUES (?, ?)
           ON CONFLICT(project_id) DO UPDATE SET thread_id = excluded.thread_id""",
        (pid, thread_id),
    )


def switch(pid, thread_id):
    pid = _text(pid, "proyecto")
    thread_id = _text(thread_id, "hilo")
    with _write_transaction() as con:
        if (
            thread_id != "main"
            and con.execute(
                "SELECT 1 FROM odyssey_threads WHERE project_id = ? AND id = ?",
                (pid, thread_id),
            ).fetchone()
            is None
        ):
            raise ValueError("El hilo no existe en este proyecto.")
        _set_active(con, pid, thread_id)


def create(pid, title, fork=False, *, agent_id=None):
    pid = _text(pid, "proyecto")
    title = _text(title, "título")
    if fork is not True and fork is not False:
        raise ValueError("La opción de copiar el hilo debe ser booleana.")
    thread_id = uuid4().hex
    with _write_transaction() as con:
        if fork:
            parent = con.execute("SELECT agent_id FROM odyssey_threads WHERE project_id=? AND id=?",
                                 (pid, _active(con, pid))).fetchone()
            agent_id = parent[0] if parent else None
        con.execute(
            "INSERT INTO odyssey_threads(project_id, id, title, created_at, agent_id) VALUES (?, ?, ?, ?, ?)",
            (pid, thread_id, title, time.time(), agent_id),
        )
        if fork:
            con.execute(
                """INSERT INTO chat_messages(id, project_id, thread_id, role, content, created_at, cognitive_mode)
                   SELECT lower(hex(randomblob(16))), project_id, ?, role, content, created_at,
                          CASE WHEN role='user' AND cognitive_mode='HITL' THEN 'HITL' ELSE '' END
                   FROM chat_messages WHERE project_id = ? AND thread_id = ?
                   ORDER BY created_at, rowid""",
                (thread_id, pid, _active(con, pid)),
            )
        _set_active(con, pid, thread_id)
    return thread_id


def items(pid):
    pid = _text(pid, "proyecto")
    with db._conn() as con:
        return [
            dict(row)
            for row in con.execute(
                """SELECT id, kind, title, body, created_at FROM odyssey_items
               WHERE project_id = ? ORDER BY created_at DESC, rowid DESC""",
                (pid,),
            )
        ]


def add(pid, kind, title, body):
    pid = _text(pid, "proyecto")
    kind = _choice(kind, _ITEM_KINDS, "tipo")
    title = _text(title, "título")
    _text(body, "contenido")
    item_id = uuid4().hex
    with db._conn() as con:
        con.execute(
            """INSERT INTO odyssey_items(project_id, id, kind, title, body, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (pid, item_id, kind, title, body, time.time()),
        )
    return item_id


def remove(pid, id):
    pid = _text(pid, "proyecto")
    item_id = _text(id, "identificador")
    with db._conn() as con:
        con.execute(
            "DELETE FROM odyssey_items WHERE project_id = ? AND id = ?", (pid, item_id)
        )


def _words(text):
    normalized = unicodedata.normalize("NFKD", text.casefold())
    unaccented = "".join(char for char in normalized if not unicodedata.combining(char))
    return set(re.findall(r"[^\W_]+", unaccented)) - _STOP_WORDS


def context(pid, query):
    pid = _text(pid, "proyecto")
    if isinstance(query, str) and not query.strip():
        return ""
    terms = _words(_text(query, "consulta"))
    if not terms:
        return ""
    with db._conn() as con:
        candidates = con.execute(
            """SELECT kind, title, body FROM odyssey_items
               WHERE project_id = ? AND kind IN ('memory', 'skill')
               ORDER BY created_at DESC, rowid DESC""",
            (pid,),
        ).fetchall()
    matches = []
    recall = (
        bool(terms & {"recuerdas", "memoria", "recuerdos", "recuerda"})
        or "sabes de mí" in query.casefold()
    )
    for row in candidates:
        score = len(terms & _words(row["body"])) + 2 * len(terms & _words(row["title"]))
        if (recall and row["kind"] == "memory") or score:
            matches.append((score, row))
    matches.sort(key=lambda match: match[0], reverse=True)
    parts = []
    remaining = _CONTEXT_LIMIT
    for _, row in matches:
        label = "Recuerdo" if row["kind"] == "memory" else "Skill"
        part = f"{label} · {row['title']}\n{row['body']}"
        parts.append(part[:remaining])
        remaining -= len(parts[-1]) + 2
        if remaining <= 0:
            break
    return "\n\n".join(parts)


def schedules(pid):
    pid = _text(pid, "proyecto")
    with db._conn() as con:
        return [
            dict(row)
            for row in con.execute(
                """SELECT id, title, kind, at, repeat FROM odyssey_schedules
               WHERE project_id = ? ORDER BY at, rowid""",
                (pid,),
            )
        ]


def schedule(pid, title, kind, at, repeat):
    pid = _text(pid, "proyecto")
    title = _text(title, "título")
    kind = _choice(kind, _SCHEDULE_KINDS, "tipo")
    at = _timestamp(at)
    repeat = _choice(repeat, _REPEAT_SECONDS, "repetición")
    schedule_id = uuid4().hex
    with db._conn() as con:
        con.execute(
            """INSERT INTO odyssey_schedules(project_id, id, title, kind, at, repeat)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (pid, schedule_id, title, kind, at, repeat),
        )
    return schedule_id


def unschedule(pid, id):
    pid = _text(pid, "proyecto")
    schedule_id = _text(id, "identificador")
    with db._conn() as con:
        con.execute(
            "DELETE FROM odyssey_schedules WHERE project_id = ? AND id = ?",
            (pid, schedule_id),
        )


def claim_due(now):
    now = _timestamp(now)
    with _write_transaction() as con:
        due = [
            dict(row)
            for row in con.execute(
                """SELECT project_id, id, title, kind, at, repeat FROM odyssey_schedules
               WHERE at <= ? ORDER BY at, rowid""",
                (now,),
            )
        ]
        for row in due:
            key = (row["project_id"], row["id"])
            period = _REPEAT_SECONDS[row["repeat"]]
            if not period:
                con.execute(
                    "DELETE FROM odyssey_schedules WHERE project_id = ? AND id = ?", key
                )
                continue
            # Claim one occurrence after downtime and keep the original cadence.
            at = row["at"]
            next_at = at + (math.floor((now - at) / period) + 1) * period
            if next_at <= now:
                next_at += period
            con.execute(
                "UPDATE odyssey_schedules SET at = ? WHERE project_id = ? AND id = ?",
                (next_at, *key),
            )
    return due


def _valid_png(png):
    if not png.startswith(_PNG_SIGNATURE):
        return False
    view = memoryview(png)
    offset = len(_PNG_SIGNATURE)
    has_data = False
    while offset + 12 <= len(png):
        size = int.from_bytes(png[offset : offset + 4], "big")
        end = offset + 8 + size
        if end + 4 > len(png):
            return False
        kind = png[offset + 4 : offset + 8]
        if crc32(view[offset + 4 : end]) != int.from_bytes(view[end : end + 4], "big"):
            return False
        if offset == len(_PNG_SIGNATURE) and (
            kind != b"IHDR"
            or size != 13
            or int.from_bytes(view[offset + 8 : offset + 12], "big") == 0
            or int.from_bytes(view[offset + 12 : offset + 16], "big") == 0
        ):
            return False
        if kind == b"IDAT" and size:
            has_data = True
        if kind == b"IEND":
            return has_data and size == 0 and end + 4 == len(png)
        offset = end + 4
    return False


def save_image(pid, title, png: bytes):
    pid = _text(pid, "proyecto")
    title = _text(title, "título")
    if not isinstance(png, bytes) or len(png) > _MAX_PNG_BYTES or not _valid_png(png):
        raise ValueError("La captura debe ser un PNG válido de hasta 5 MiB.")
    image_id = uuid4().hex
    with db._conn() as con:
        con.execute(
            """INSERT INTO odyssey_gallery(project_id, id, title, created_at, png)
               VALUES (?, ?, ?, ?, ?)""",
            (pid, image_id, title, time.time(), png),
        )
        con.execute(
            """DELETE FROM odyssey_gallery WHERE rowid IN (
                   SELECT rowid FROM odyssey_gallery WHERE project_id = ?
                   ORDER BY rowid DESC LIMIT -1 OFFSET ?
               )""",
            (pid, _GALLERY_LIMIT),
        )
    return image_id


def gallery(pid):
    pid = _text(pid, "proyecto")
    with db._conn() as con:
        return [
            dict(row)
            for row in con.execute(
                """SELECT id, title, created_at FROM odyssey_gallery
               WHERE project_id = ? ORDER BY rowid DESC""",
                (pid,),
            )
        ]


def image(pid, id):
    pid = _text(pid, "proyecto")
    image_id = _text(id, "identificador")
    with db._conn() as con:
        row = con.execute(
            "SELECT png FROM odyssey_gallery WHERE project_id = ? AND id = ?",
            (pid, image_id),
        ).fetchone()
    if row is None:
        raise ValueError("La imagen no existe en este proyecto.")
    return row["png"]


def delete_image(pid, id):
    pid = _text(pid, "proyecto")
    image_id = _text(id, "identificador")
    with db._conn() as con:
        con.execute(
            "DELETE FROM odyssey_gallery WHERE project_id = ? AND id = ?",
            (pid, image_id),
        )
