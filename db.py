"""SQLite persistence layer for .eter Swarm (Projects, Runs, Kanban DAG, and Pipelines)."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

DB_PATH = Path.home() / ".config" / "eter-swarm" / "swarm.db"
DEFAULT_PROJECT_ID = "eter-swarm"


_scoped_connection: ContextVar[sqlite3.Connection | None] = ContextVar("swarm_db", default=None)


@contextmanager
def connection_scope():
    """Reuse the default connection for one synchronous snapshot, never across awaits."""
    if _scoped_connection.get() is not None:
        yield
        return
    with _conn() as con:
        # sqlite3 does not begin a transaction for SELECT. Pin all reads in a
        # snapshot to one committed version, including with concurrent writers.
        con.execute("BEGIN")
        token = _scoped_connection.set(con)
        try:
            yield
        finally:
            _scoped_connection.reset(token)


@contextmanager
def _conn(db_path: Path | None = None, *, timeout=30):
    if db_path is None and (con := _scoped_connection.get()) is not None:
        yield con
        return
    target = db_path or DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(target), timeout=timeout)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def init_db(db_path: Path | None = None, default_cwd: str | None = None) -> None:
    with _conn(db_path) as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS studio_guides (
                pid TEXT NOT NULL, source TEXT NOT NULL, name TEXT NOT NULL, digest TEXT NOT NULL,
                body TEXT NOT NULL, active INTEGER NOT NULL, installed REAL NOT NULL,
                PRIMARY KEY(pid,source)
            );
            CREATE TABLE IF NOT EXISTS studio_packages (
                pid TEXT NOT NULL, source TEXT NOT NULL, digest TEXT NOT NULL,
                blob BLOB NOT NULL, stamp REAL NOT NULL, PRIMARY KEY(pid,source,digest)
            );
            CREATE TABLE IF NOT EXISTS studio_runtime (
                pid TEXT NOT NULL, source TEXT NOT NULL, digest TEXT NOT NULL,
                folder TEXT NOT NULL, body_hash TEXT NOT NULL, scripts TEXT NOT NULL,
                PRIMARY KEY(pid,source)
            );
            CREATE TABLE IF NOT EXISTS studio_review (
                pid TEXT NOT NULL, digest TEXT NOT NULL, source TEXT NOT NULL,
                body TEXT NOT NULL, stamp REAL NOT NULL, PRIMARY KEY(pid,source,digest)
            );
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                cwd TEXT NOT NULL,
                quality_gates_json TEXT DEFAULT '[]',
                inject_context INTEGER NOT NULL DEFAULT 1,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                project_id TEXT DEFAULT 'eter-swarm',
                mission_id TEXT,
                slot_id INTEGER NOT NULL,
                thread_id TEXT,
                model TEXT,
                effort TEXT,
                routing_reason TEXT,
                status TEXT,
                exit_code INTEGER,
                input_tokens INTEGER DEFAULT 0,
                output_tokens INTEGER DEFAULT 0,
                cwd TEXT,
                worktree_path TEXT,
                worktree_branch TEXT,
                base_sha TEXT,
                quality_gates_json TEXT,
                prompt TEXT,
                last_message TEXT,
                started_at REAL,
                finished_at REAL
            );
            CREATE TABLE IF NOT EXISTS kanban_tasks (
                id TEXT PRIMARY KEY,
                project_id TEXT DEFAULT 'eter-swarm',
                title TEXT NOT NULL,
                prompt TEXT NOT NULL,
                column_name TEXT NOT NULL DEFAULT 'backlog',
                slot_id INTEGER NOT NULL DEFAULT 1,
                depends_on TEXT DEFAULT '',
                cwd TEXT NOT NULL,
                use_worktree INTEGER NOT NULL DEFAULT 1,
                run_id TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pipelines (
                id TEXT PRIMARY KEY,
                project_id TEXT DEFAULT 'eter-swarm',
                title TEXT NOT NULL,
                goal TEXT NOT NULL,
                cwd TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'running',
                stage TEXT NOT NULL DEFAULT 'plan',
                qa_verdict TEXT DEFAULT '',
                repair_rounds INTEGER DEFAULT 0,
                planner_slot INTEGER NOT NULL,
                builder_slot INTEGER NOT NULL,
                qa_slot INTEGER NOT NULL,
                quality_gates_json TEXT DEFAULT '[]',
                summary TEXT DEFAULT '',
                started_at REAL NOT NULL,
                finished_at REAL
            );
            CREATE TABLE IF NOT EXISTS orchestration (
                project_id TEXT PRIMARY KEY,
                data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS mission_performance (
                project TEXT, mission TEXT, revision INTEGER, task TEXT, agent INTEGER,
                model TEXT, kind TEXT, outcome TEXT, ms INTEGER, tokens INTEGER, budget INTEGER,
                causes TEXT, prefs TEXT, stamp REAL, level TEXT,
                PRIMARY KEY(project,mission,revision,task)
            );
            CREATE INDEX IF NOT EXISTS mission_score ON mission_performance(project,stamp DESC);
            CREATE TABLE IF NOT EXISTS mission_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                mission_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                created_at REAL NOT NULL,
                event TEXT NOT NULL,
                task_id TEXT,
                details_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS mission_events_order ON mission_events(mission_id, seq);
            CREATE TABLE IF NOT EXISTS chat_messages (
                id TEXT PRIMARY KEY,
                project_id TEXT DEFAULT 'eter-swarm',
                role TEXT NOT NULL,
                slot_id INTEGER,
                model TEXT DEFAULT '',
                effort TEXT DEFAULT '',
                content TEXT NOT NULL,
                sources_json TEXT DEFAULT '[]',
                images_json TEXT DEFAULT '[]',
                learned_id TEXT DEFAULT '',
                cognitive_mode TEXT DEFAULT '',
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chat_deliveries (
                id TEXT PRIMARY KEY,
                message_id TEXT NOT NULL,
                name TEXT NOT NULL,
                content BLOB NOT NULL
            );
            CREATE INDEX IF NOT EXISTS delivery_message ON chat_deliveries(message_id);
            CREATE TRIGGER IF NOT EXISTS remove_chat_deliveries AFTER DELETE ON chat_messages
            BEGIN
                DELETE FROM chat_deliveries WHERE message_id=OLD.id;
            END;
            CREATE TABLE IF NOT EXISTS attachment_sessions (
                owner TEXT PRIMARY KEY
            );
            CREATE TABLE IF NOT EXISTS attachments (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                owner TEXT NOT NULL,
                upload_key TEXT NOT NULL,
                name TEXT NOT NULL,
                media_type TEXT NOT NULL,
                content BLOB NOT NULL,
                expires_at REAL NOT NULL,
                message_id TEXT,
                mission_id TEXT,
                UNIQUE(owner, project_id, upload_key),
                CHECK ((message_id IS NULL) = (mission_id IS NULL))
            );
            CREATE INDEX IF NOT EXISTS attachments_mission ON attachments(project_id, mission_id);
            CREATE INDEX IF NOT EXISTS attachments_message ON attachments(project_id, message_id);
            CREATE INDEX IF NOT EXISTS attachments_expiry ON attachments(expires_at) WHERE message_id IS NULL;
            CREATE TABLE IF NOT EXISTS chat_send_receipts (
                owner TEXT NOT NULL,
                project_id TEXT NOT NULL,
                send_key TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                message TEXT NOT NULL,
                PRIMARY KEY(owner, project_id, send_key)
            );
            CREATE TABLE IF NOT EXISTS knowledge_entries (
                id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                summary TEXT NOT NULL,
                sources_json TEXT DEFAULT '[]',
                tags TEXT DEFAULT '',
                origin TEXT DEFAULT 'auto-web',
                revisions INTEGER DEFAULT 1,
                links_json TEXT DEFAULT '[]',
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS supervisor_inbox (
                id TEXT PRIMARY KEY,
                project_id TEXT DEFAULT 'eter-swarm',
                message TEXT NOT NULL,
                images_json TEXT DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'pending',
                reply TEXT DEFAULT '',
                created_at REAL NOT NULL,
                answered_at REAL
            );
            CREATE TABLE IF NOT EXISTS library_docs (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                file_path TEXT NOT NULL,
                pages INTEGER DEFAULT 0,
                chunks INTEGER DEFAULT 0,
                size_bytes INTEGER DEFAULT 0,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS library_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id TEXT NOT NULL,
                doc_name TEXT NOT NULL,
                page INTEGER DEFAULT 1,
                chunk_index INTEGER DEFAULT 0,
                content TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS library_chunks_fts USING fts5(
                content,
                doc_name,
                content='library_chunks',
                content_rowid='id',
                tokenize='unicode61 remove_diacritics 2'
            );
            """
        )
        # Safe forward migrations
        for tbl, col, ddl in (
            ("runs", "base_sha", "ALTER TABLE runs ADD COLUMN base_sha TEXT"),
            ("runs", "quality_gates_json", "ALTER TABLE runs ADD COLUMN quality_gates_json TEXT"),
            ("runs", "project_id", "ALTER TABLE runs ADD COLUMN project_id TEXT DEFAULT 'eter-swarm'"),
            ("kanban_tasks", "project_id", "ALTER TABLE kanban_tasks ADD COLUMN project_id TEXT DEFAULT 'eter-swarm'"),
            ("kanban_tasks", "depends_on", "ALTER TABLE kanban_tasks ADD COLUMN depends_on TEXT DEFAULT ''"),
            ("pipelines", "project_id", "ALTER TABLE pipelines ADD COLUMN project_id TEXT DEFAULT 'eter-swarm'"),
            ("chat_messages", "sources_json", "ALTER TABLE chat_messages ADD COLUMN sources_json TEXT DEFAULT '[]'"),
            ("chat_messages", "images_json", "ALTER TABLE chat_messages ADD COLUMN images_json TEXT DEFAULT '[]'"),
            ("chat_messages", "learned_id", "ALTER TABLE chat_messages ADD COLUMN learned_id TEXT DEFAULT ''"),
            ("chat_messages", "cognitive_mode", "ALTER TABLE chat_messages ADD COLUMN cognitive_mode TEXT DEFAULT ''"),
            ("knowledge_entries", "revisions", "ALTER TABLE knowledge_entries ADD COLUMN revisions INTEGER DEFAULT 1"),
            ("knowledge_entries", "links_json", "ALTER TABLE knowledge_entries ADD COLUMN links_json TEXT DEFAULT '[]'"),
            ("supervisor_inbox", "images_json", "ALTER TABLE supervisor_inbox ADD COLUMN images_json TEXT DEFAULT '[]'"),
        ):
            cols = {r["name"] for r in con.execute(f"PRAGMA table_info({tbl})").fetchall()}
            if col not in cols:
                con.execute(ddl)

        # Ensure default project exists
        cnt = con.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
        if cnt == 0:
            con.execute(
                """
                INSERT INTO projects (id, name, cwd, quality_gates_json, inject_context, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    DEFAULT_PROJECT_ID,
                    ".eter Swarm",
                    default_cwd or "/home/eter/.gemini/antigravity/scratch/eter-swarm",
                    json.dumps(["python3 -m py_compile server.py db.py", ".venv/bin/pytest -q"]),
                    1,
                    time.time(),
                ),
            )


    # Upgrade the same database used by this caller, including restored snapshots.
    import odyssey_store
    odyssey_store.init(db_path)


def _decode_project(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    try:
        d["quality_gates"] = json.loads(d.get("quality_gates_json") or "[]")
    except ValueError:
        d["quality_gates"] = []
    d["inject_context"] = bool(d.get("inject_context", 1))
    return d


def list_projects(db_path: Path | None = None) -> list[dict[str, Any]]:
    with _conn(db_path) as con:
        rows = con.execute("SELECT * FROM projects ORDER BY created_at ASC").fetchall()
    return [_decode_project(r) for r in rows]


def get_project(project_id: str, db_path: Path | None = None) -> dict[str, Any] | None:
    with _conn(db_path) as con:
        row = con.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    return _decode_project(row) if row else None


def upsert_project(proj: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    rec = {
        "id": proj["id"],
        "name": proj["name"],
        "cwd": proj["cwd"],
        "quality_gates_json": json.dumps(proj.get("quality_gates") or [], ensure_ascii=False),
        "inject_context": 1 if proj.get("inject_context", True) else 0,
        "created_at": proj.get("created_at", time.time()),
    }
    with _conn(db_path) as con:
        con.execute(
            """
            INSERT OR REPLACE INTO projects (id, name, cwd, quality_gates_json, inject_context, created_at)
            VALUES (:id, :name, :cwd, :quality_gates_json, :inject_context, :created_at)
            """,
            rec,
        )
    return get_project(rec["id"], db_path) or proj


def delete_project(project_id: str, db_path: Path | None = None) -> None:
    if project_id == DEFAULT_PROJECT_ID:
        return
    with _conn(db_path) as con:
        con.execute("DELETE FROM orchestration WHERE project_id = ?", (project_id,))
        con.execute("DELETE FROM odyssey_schedules WHERE project_id = ?", (project_id,))
        con.execute("DELETE FROM studio_guides WHERE pid=?", (project_id,))
        con.execute("DELETE FROM studio_review WHERE pid=?", (project_id,))
        con.execute("DELETE FROM studio_packages WHERE pid=?", (project_id,))
        con.execute("DELETE FROM studio_runtime WHERE pid=?", (project_id,))
        con.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    import shutil

    import studio_packages
    shutil.rmtree(studio_packages.base(project_id, db_path), ignore_errors=True)


def save_run(rec: dict[str, Any], db_path: Path | None = None) -> None:
    rec.setdefault("project_id", DEFAULT_PROJECT_ID)
    rec.setdefault("base_sha", None)
    rec.setdefault("quality_gates_json", None)
    with _conn(db_path) as con:
        con.execute(
            """
            INSERT OR REPLACE INTO runs (
                run_id, project_id, mission_id, slot_id, thread_id, model, effort, routing_reason,
                status, exit_code, input_tokens, output_tokens, cwd,
                worktree_path, worktree_branch, base_sha, quality_gates_json,
                prompt, last_message, started_at, finished_at
            ) VALUES (
                :run_id, :project_id, :mission_id, :slot_id, :thread_id, :model, :effort, :routing_reason,
                :status, :exit_code, :input_tokens, :output_tokens, :cwd,
                :worktree_path, :worktree_branch, :base_sha, :quality_gates_json,
                :prompt, :last_message, :started_at, :finished_at
            )
            """,
            rec,
        )


def get_slot_totals(db_path: Path | None = None) -> dict[int, dict[str, int]]:
    """Count Codex conversation counters once, including resumed runs.

    Codex turn.completed reports cumulative conversation usage. Stored run
    rows preserve those raw counters; summing them charges the same history
    repeatedly. Other providers store per-run usage and remain additive.
    """
    out: dict[int, dict[str, int]] = {}
    with _conn(db_path) as con:
        rows = con.execute(
            """
            WITH counters AS (
                SELECT slot_id,
                       CASE WHEN model LIKE 'gpt-%' AND COALESCE(thread_id, '') != ''
                            THEN 'codex_thread' ELSE 'run' END AS counter_kind,
                       CASE WHEN model LIKE 'gpt-%' AND COALESCE(thread_id, '') != ''
                            THEN thread_id ELSE run_id END AS counter_id,
                       COUNT(*) AS run_count,
                       MAX(COALESCE(input_tokens, 0)) AS in_tok,
                       MAX(COALESCE(output_tokens, 0)) AS out_tok
                FROM runs
                GROUP BY slot_id, counter_kind, counter_id
            )
            SELECT slot_id, SUM(run_count) AS runs,
                   SUM(in_tok) AS in_tok, SUM(out_tok) AS out_tok
            FROM counters
            GROUP BY slot_id
            """
        ).fetchall()
    for r in rows:
        out[int(r["slot_id"])] = {
            "runs": int(r["runs"]),
            "input_tokens": int(r["in_tok"]),
            "output_tokens": int(r["out_tok"]),
        }
    return out


def get_latest_runs_by_slot(db_path: Path | None = None) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    with _conn(db_path) as con:
        rows = con.execute(
            """
            SELECT r.* FROM runs r
            INNER JOIN (
                SELECT slot_id, MAX(started_at) AS max_ts FROM runs GROUP BY slot_id
            ) latest ON r.slot_id = latest.slot_id AND r.started_at = latest.max_ts
            """
        ).fetchall()
    for r in rows:
        out[int(r["slot_id"])] = dict(r)
    return out


def get_project_threads(db_path: Path | None = None) -> dict[tuple[str, int], str]:
    """Restore the latest session for each project/unit, including fresh-session resets."""
    with _conn(db_path) as con:
        rows = con.execute(
            """SELECT project_id, slot_id, thread_id FROM (
                SELECT project_id, slot_id, thread_id,
                       ROW_NUMBER() OVER (
                           PARTITION BY project_id, slot_id ORDER BY started_at DESC, rowid DESC
                       ) AS position
                FROM runs
            ) WHERE position = 1 AND thread_id IS NOT NULL"""
        ).fetchall()
    return {(r["project_id"], r["slot_id"]): r["thread_id"] for r in rows}


def get_recent_runs(limit: int = 30, project_id: str | None = None, db_path: Path | None = None,
                    *, preview: bool = False) -> list[dict[str, Any]]:
    columns = ("run_id, project_id, mission_id, slot_id, thread_id, model, effort, routing_reason, "
               "status, exit_code, input_tokens, output_tokens, cwd, worktree_path, worktree_branch, "
               "base_sha, quality_gates_json, prompt, started_at, finished_at, "
               "substr(last_message,1,12000) AS last_message" if preview else "*")
    with _conn(db_path) as con:
        if project_id:
            rows = con.execute(
                f"SELECT {columns} FROM runs WHERE project_id = ? ORDER BY started_at DESC LIMIT ?", (project_id, limit)
            ).fetchall()
        else:
            rows = con.execute(f"SELECT {columns} FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def list_kanban(project_id: str | None = None, db_path: Path | None = None) -> list[dict[str, Any]]:
    with _conn(db_path) as con:
        if project_id:
            rows = con.execute(
                "SELECT * FROM kanban_tasks WHERE project_id = ? ORDER BY created_at ASC", (project_id,)
            ).fetchall()
        else:
            rows = con.execute("SELECT * FROM kanban_tasks ORDER BY created_at ASC").fetchall()
    return [dict(r) for r in rows]


def upsert_kanban(task: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    now = time.time()
    task.setdefault("project_id", DEFAULT_PROJECT_ID)
    task.setdefault("depends_on", "")
    task.setdefault("created_at", now)
    task["updated_at"] = now
    with _conn(db_path) as con:
        con.execute(
            """
            INSERT OR REPLACE INTO kanban_tasks (
                id, project_id, title, prompt, column_name, slot_id, depends_on,
                cwd, use_worktree, run_id, created_at, updated_at
            ) VALUES (
                :id, :project_id, :title, :prompt, :column_name, :slot_id, :depends_on,
                :cwd, :use_worktree, :run_id, :created_at, :updated_at
            )
            """,
            task,
        )
    return task


def update_kanban_fields(task_id: str, db_path: Path | None = None, **fields: Any) -> dict[str, Any] | None:
    if not fields:
        return None
    fields["updated_at"] = time.time()
    sets = ", ".join(f"{k} = :{k}" for k in fields)
    fields["id"] = task_id
    with _conn(db_path) as con:
        con.execute(f"UPDATE kanban_tasks SET {sets} WHERE id = :id", fields)
        row = con.execute("SELECT * FROM kanban_tasks WHERE id = ?", (task_id,)).fetchone()
    return dict(row) if row else None


def delete_kanban(task_id: str, db_path: Path | None = None) -> None:
    with _conn(db_path) as con:
        con.execute("DELETE FROM kanban_tasks WHERE id = ?", (task_id,))


def get_unblocked_backlog(project_id: str, db_path: Path | None = None) -> list[dict[str, Any]]:
    """Return backlog tasks in project whose depends_on parent is empty or already 'done'."""
    tasks = list_kanban(project_id, db_path)
    by_id = {t["id"]: t for t in tasks}
    ready: list[dict[str, Any]] = []
    for t in tasks:
        if t["column_name"] != "backlog":
            continue
        dep = (t.get("depends_on") or "").strip()
        if not dep or (dep in by_id and by_id[dep]["column_name"] == "done"):
            ready.append(t)
    return ready


def save_pipeline(pipe: dict[str, Any], db_path: Path | None = None) -> None:
    rec = {
        "id": pipe["id"],
        "project_id": pipe.get("project_id", DEFAULT_PROJECT_ID),
        "title": pipe["title"],
        "goal": pipe.get("goal", ""),
        "cwd": pipe.get("cwd", ""),
        "status": pipe.get("status", "running"),
        "stage": pipe.get("stage", ""),
        "qa_verdict": pipe.get("qa_verdict", ""),
        "repair_rounds": int(pipe.get("repair_rounds", 0)),
        "planner_slot": int(pipe["planner_slot"]),
        "builder_slot": int(pipe["builder_slot"]),
        "qa_slot": int(pipe["qa_slot"]),
        "quality_gates_json": json.dumps(pipe.get("quality_gates") or [], ensure_ascii=False),
        "summary": pipe.get("summary", ""),
        "started_at": pipe.get("started_at", time.time()),
        "finished_at": pipe.get("finished_at"),
    }
    with _conn(db_path) as con:
        con.execute(
            """
            INSERT OR REPLACE INTO pipelines (
                id, project_id, title, goal, cwd, status, stage, qa_verdict, repair_rounds,
                planner_slot, builder_slot, qa_slot, quality_gates_json, summary, started_at, finished_at
            ) VALUES (
                :id, :project_id, :title, :goal, :cwd, :status, :stage, :qa_verdict, :repair_rounds,
                :planner_slot, :builder_slot, :qa_slot, :quality_gates_json, :summary, :started_at, :finished_at
            )
            """,
            rec,
        )


def list_pipelines(limit: int = 15, project_id: str | None = None, db_path: Path | None = None) -> list[dict[str, Any]]:
    with _conn(db_path) as con:
        if project_id:
            rows = con.execute(
                "SELECT * FROM pipelines WHERE project_id = ? ORDER BY started_at DESC LIMIT ?", (project_id, limit)
            ).fetchall()
        else:
            rows = con.execute("SELECT * FROM pipelines ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        try:
            item["quality_gates"] = json.loads(item.get("quality_gates_json") or "[]")
        except ValueError:
            item["quality_gates"] = []
        out.append(item)
    return out


def active_thread(con, project_id):
    row = con.execute("SELECT thread_id FROM odyssey_active WHERE project_id=?", (project_id,)).fetchone()
    return row[0] if row else "main"


def add_chat_message(msg: dict[str, Any], db_path: Path | None = None, *, orchestration: dict | None = None,
                     submission: dict | None = None, deliveries=()) -> dict[str, Any]:
    sources = msg.get("sources") or []
    images = msg.get("images") or []
    rec = {
        "id": msg["id"],
        "project_id": msg.get("project_id", DEFAULT_PROJECT_ID),
        "role": msg["role"],
        "slot_id": msg.get("slot_id"),
        "model": msg.get("model", ""),
        "effort": msg.get("effort", ""),
        "content": msg["content"],
        "sources_json": json.dumps(sources, ensure_ascii=False),
        "images_json": json.dumps(images, ensure_ascii=False),
        "learned_id": msg.get("learned_id", ""),
        "cognitive_mode": msg.get("cognitive_mode", ""),
        "created_at": msg.get("created_at", time.time()),
    }
    with _conn(db_path) as con:
        rec["thread_id"] = msg.get("thread_id") or active_thread(con, rec["project_id"])
        out = dict(rec, sources=sources, images=images)
        if orchestration is not None:
            _write_flow(con, rec["project_id"], orchestration)
        con.execute(
            """
            INSERT OR REPLACE INTO chat_messages (
                id, project_id, thread_id, role, slot_id, model, effort, content, sources_json, images_json, learned_id, cognitive_mode, created_at
            ) VALUES (
                :id, :project_id, :thread_id, :role, :slot_id, :model, :effort, :content, :sources_json, :images_json, :learned_id, :cognitive_mode, :created_at
            )
            """,
            rec,
        )
        if deliveries:
            out["deliveries"] = []
            for file in deliveries:
                key = uuid.uuid4().hex
                con.execute("INSERT INTO chat_deliveries(id,message_id,name,content) VALUES(?,?,?,?)",
                            (key, rec["id"], file["name"], file["content"]))
                out["deliveries"].append({"id": key, "name": file["name"], "size": len(file["content"])})
        if submission:
            out["attachments"] = _bind_attachments(con, rec, **submission)
            con.execute("INSERT INTO chat_send_receipts VALUES (?,?,?,?,?)",
                        (submission["owner"], rec["project_id"], submission["send_key"],
                         submission["fingerprint"], json.dumps(out, ensure_ascii=False)))
    return out


def read_delivery(project_id, file_id):
    with _conn() as con:
        row = con.execute(
            "SELECT d.name,d.content FROM chat_deliveries d JOIN chat_messages m ON d.message_id=m.id "
            "WHERE d.id=? AND m.project_id=? AND m.thread_id=? AND m.role='leader'",
            (file_id, project_id, active_thread(con, project_id)),
        ).fetchone()
        return dict(row) if row else None


def list_chat_messages(project_id: str, limit: int = 80, db_path: Path | None = None, *, preview: bool = False,
                       thread_id: str | None = None, before: str | None = None) -> list[dict[str, Any]]:
    columns = ("id, project_id, thread_id, role, slot_id, model, effort, sources_json, images_json, learned_id, "
               "cognitive_mode, created_at, substr(content,1,24000) AS content, "
               "length(content)>24000 AS content_truncated" if preview else "*")
    with _conn(db_path) as con:
        thread_id = thread_id or active_thread(con, project_id)
        params = (project_id, thread_id)
        cursor_filter = ""
        if before is not None:
            cursor = con.execute(
                "SELECT created_at, rowid FROM chat_messages WHERE project_id=? AND thread_id=? AND id=?",
                (*params, before),
            ).fetchone()
            if cursor is None:
                raise ValueError("El mensaje de referencia no pertenece al hilo.")
            cursor_filter = " AND (created_at, rowid) < (?, ?)"
            params += tuple(cursor)
        rows = con.execute(
            f"SELECT {columns} FROM chat_messages WHERE project_id=? AND thread_id=?"
            f"{cursor_filter} ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
        files = {}
        deliveries = {}
        if rows:
            placeholders = ",".join("?" for _ in rows)
            for file in con.execute(
                f"SELECT id,name,media_type,message_id FROM attachments WHERE project_id=? "
                f"AND message_id IN ({placeholders}) ORDER BY rowid",
                (project_id, *(row["id"] for row in rows)),
            ):
                files.setdefault(file["message_id"], []).append(_attachment_metadata(file))
            for file in con.execute(
                f"SELECT id,name,length(content) AS size,message_id FROM chat_deliveries "
                f"WHERE message_id IN ({placeholders}) ORDER BY rowid",
                tuple(row["id"] for row in rows),
            ):
                deliveries.setdefault(file["message_id"], []).append(
                    {"id": file["id"], "name": file["name"], "size": file["size"]})
    out = []
    for r in reversed(rows):
        item = dict(r)
        if not item.get("content_truncated"):
            item.pop("content_truncated", None)
        try:
            item["sources"] = json.loads(item.get("sources_json") or "[]")
        except ValueError:
            item["sources"] = []
        try:
            item["images"] = json.loads(item.get("images_json") or "[]")
        except ValueError:
            item["images"] = []
        if r["id"] in files:
            item["attachments"] = files[r["id"]]
        if r["id"] in deliveries:
            item["deliveries"] = deliveries[r["id"]]
        out.append(item)
    return out


def clear_chat_messages(project_id: str, db_path: Path | None = None) -> None:
    with _conn(db_path) as con:
        con.execute("DELETE FROM orchestration WHERE project_id = ?", (project_id,))
        con.execute("DELETE FROM chat_messages WHERE project_id = ? AND thread_id = ?",
                    (project_id, active_thread(con, project_id)))
        con.execute("UPDATE runs SET thread_id = NULL WHERE project_id = ?", (project_id,))


def upsert_knowledge_entry(entry: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    sources = entry.get("sources") or []
    links = entry.get("links") or []
    rec = {
        "id": entry["id"],
        "topic": (entry.get("topic") or "Conocimiento").strip()[:160],
        "summary": (entry.get("summary") or "").strip()[:1800],
        "sources_json": json.dumps(sources, ensure_ascii=False),
        "tags": (entry.get("tags") or "").strip()[:160],
        "origin": entry.get("origin", "auto-web"),
        "revisions": int(entry.get("revisions") or 1),
        "links_json": json.dumps(links, ensure_ascii=False),
        "updated_at": entry.get("updated_at", time.time()),
    }
    with _conn(db_path) as con:
        con.execute(
            """
            INSERT OR REPLACE INTO knowledge_entries (
                id, topic, summary, sources_json, tags, origin, revisions, links_json, updated_at
            ) VALUES (
                :id, :topic, :summary, :sources_json, :tags, :origin, :revisions, :links_json, :updated_at
            )
            """,
            rec,
        )
    out = dict(rec)
    out["sources"] = sources
    out["links"] = links
    return out


def list_knowledge_entries(limit: int = 60, db_path: Path | None = None) -> list[dict[str, Any]]:
    with _conn(db_path) as con:
        rows = con.execute(
            "SELECT * FROM knowledge_entries ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        try:
            item["sources"] = json.loads(item.get("sources_json") or "[]")
        except ValueError:
            item["sources"] = []
        try:
            item["links"] = json.loads(item.get("links_json") or "[]")
        except ValueError:
            item["links"] = []
        out.append(item)
    return out


def delete_knowledge_entry(entry_id: str, db_path: Path | None = None) -> None:
    with _conn(db_path) as con:
        con.execute("DELETE FROM knowledge_entries WHERE id = ?", (entry_id,))


def add_supervisor_inbox(item: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    images = item.get("images") or []
    rec = {
        "id": item["id"],
        "project_id": item.get("project_id", DEFAULT_PROJECT_ID),
        "message": (item.get("message") or "").strip(),
        "images_json": json.dumps(images, ensure_ascii=False),
        "status": item.get("status", "pending"),
        "reply": item.get("reply", ""),
        "created_at": item.get("created_at", time.time()),
        "answered_at": item.get("answered_at"),
    }
    with _conn(db_path) as con:
        con.execute(
            """
            INSERT OR REPLACE INTO supervisor_inbox (
                id, project_id, message, images_json, status, reply, created_at, answered_at
            ) VALUES (
                :id, :project_id, :message, :images_json, :status, :reply, :created_at, :answered_at
            )
            """,
            rec,
        )
    out = dict(rec)
    out["images"] = images
    return out


def list_supervisor_inbox(
    limit: int = 30, only_pending: bool = False, db_path: Path | None = None,
    *, project_id: str | None = None,
) -> list[dict[str, Any]]:
    conditions = []
    params: list[Any] = []
    if only_pending:
        conditions.append("status = 'pending'")
    if project_id is not None:
        conditions.append("project_id = ?")
        params.append(project_id)
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    with _conn(db_path) as con:
        rows = con.execute(
            f"SELECT * FROM supervisor_inbox{where} ORDER BY created_at DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        try:
            item["images"] = json.loads(item.get("images_json") or "[]")
        except ValueError:
            item["images"] = []
        out.append(item)
    return out


def get_supervisor_inbox_item(inbox_id: str, db_path: Path | None = None) -> dict[str, Any] | None:
    with _conn(db_path) as con:
        row = con.execute("SELECT * FROM supervisor_inbox WHERE id = ?", (inbox_id,)).fetchone()
    return dict(row) if row else None


def resolve_supervisor_inbox(inbox_id: str, reply: str, db_path: Path | None = None) -> None:
    with _conn(db_path) as con:
        con.execute(
            "UPDATE supervisor_inbox SET status = 'answered', reply = ?, answered_at = ? WHERE id = ?",
            (reply, time.time(), inbox_id),
        )


def add_library_doc(
    doc: dict[str, Any],
    chunks: list[dict[str, Any]],
    db_path: Path | None = None,
) -> dict[str, Any]:
    rec = {
        "id": doc["id"],
        "name": doc["name"],
        "file_path": doc["file_path"],
        "pages": int(doc.get("pages") or 0),
        "chunks": len(chunks),
        "size_bytes": int(doc.get("size_bytes") or 0),
        "created_at": doc.get("created_at", time.time()),
    }
    with _conn(db_path) as con:
        con.execute(
            """
            INSERT OR REPLACE INTO library_docs (id, name, file_path, pages, chunks, size_bytes, created_at)
            VALUES (:id, :name, :file_path, :pages, :chunks, :size_bytes, :created_at)
            """,
            rec,
        )
        # Remove old chunks if replacing
        old_ids = [r["id"] for r in con.execute("SELECT id, content, doc_name FROM library_chunks WHERE doc_id = ?", (rec["id"],)).fetchall()]
        if old_ids:
            con.execute("DELETE FROM library_chunks WHERE doc_id = ?", (rec["id"],))
            con.execute("INSERT INTO library_chunks_fts(library_chunks_fts) VALUES('rebuild')")
        for ch in chunks:
            cur = con.execute(
                "INSERT INTO library_chunks (doc_id, doc_name, page, chunk_index, content) VALUES (?, ?, ?, ?, ?)",
                (rec["id"], rec["name"], int(ch.get("page") or 1), int(ch.get("chunk_index") or 0), ch["content"]),
            )
            con.execute(
                "INSERT INTO library_chunks_fts (rowid, content, doc_name) VALUES (?, ?, ?)",
                (cur.lastrowid, ch["content"], rec["name"]),
            )
    return rec


def list_library_docs(db_path: Path | None = None) -> list[dict[str, Any]]:
    with _conn(db_path) as con:
        rows = con.execute("SELECT * FROM library_docs ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]


def delete_library_doc(doc_id: str, db_path: Path | None = None) -> dict[str, Any] | None:
    with _conn(db_path) as con:
        row = con.execute("SELECT * FROM library_docs WHERE id = ?", (doc_id,)).fetchone()
        if not row:
            return None
        con.execute("DELETE FROM library_docs WHERE id = ?", (doc_id,))
        con.execute("DELETE FROM library_chunks WHERE doc_id = ?", (doc_id,))
        con.execute("INSERT INTO library_chunks_fts(library_chunks_fts) VALUES('rebuild')")
    return dict(row)


def search_library_chunks(query: str, limit: int = 5, db_path: Path | None = None) -> list[dict[str, Any]]:
    import re as _re

    tokens = [t for t in _re.findall(r"[a-zA-Z0-9áéíóúñÁÉÍÓÚÑ_]{3,}", query or "") if t.lower() not in {"para", "como", "esta", "este", "esto", "sobre", "con", "del", "las", "los", "una", "unos", "que", "por", "cual", "donde", "fairy"}]
    if not tokens:
        return []
    fts_query = " OR ".join(f'"{t}"' for t in tokens[:10])
    with _conn(db_path) as con:
        try:
            rows = con.execute(
                """
                SELECT c.id, c.doc_id, c.doc_name, c.page, c.chunk_index, c.content,
                       bm25(library_chunks_fts) AS score
                FROM library_chunks_fts f
                JOIN library_chunks c ON c.id = f.rowid
                WHERE library_chunks_fts MATCH ?
                ORDER BY score ASC
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
            return [dict(r) for r in rows]
        except sqlite3.OperationalError:
            # Safe LIKE fallback if FTS query syntax fails
            like = f"%{tokens[0]}%"
            rows = con.execute(
                "SELECT id, doc_id, doc_name, page, chunk_index, content, 0.0 AS score FROM library_chunks WHERE content LIKE ? LIMIT ?",
                (like, limit),
            ).fetchall()
            return [dict(r) for r in rows]




def finish_kanban_run(task_id: str, run_id: str, status: str) -> None:
    """A late completion must not move a card that already belongs to another run."""
    with _conn() as con:
        con.execute("UPDATE kanban_tasks SET column_name=?, updated_at=? "
                    "WHERE id=? AND run_id=? AND column_name='running'",
                    ("backlog" if status == "error" else "review", time.time(), task_id, run_id))


def recover_interrupted(db_path: Path | None = None) -> None:
    """Called once by the serving process. Never replay a potentially mutating job."""
    now = time.time()
    with _conn(db_path) as con:
        con.execute("UPDATE pipelines SET status='stopped', finished_at=?, "
                    "stage='Interrumpido al reiniciar · ' || stage WHERE status='running'", (now,))
        con.execute("UPDATE runs SET status='stopped', finished_at=? WHERE status='running'", (now,))
        con.execute("UPDATE kanban_tasks SET column_name='review', updated_at=? "
                    "WHERE column_name='running'", (now,))

def chat_content(project_id: str, message_id: str) -> str | None:
    with _conn() as con:
        row = con.execute("SELECT content FROM chat_messages WHERE project_id=? AND id=? AND thread_id=?",
                          (project_id, message_id, active_thread(con, project_id))).fetchone()
    return row["content"] if row else None


def append_mission_event(mission_id, revision, event, task_id, details):
    # Never join a snapshot or hold up dispatch behind a busy writer.
    with _conn(DB_PATH, timeout=0.05) as con:
        con.execute(
            """INSERT INTO mission_events(mission_id, revision, created_at, event, task_id, details_json)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (mission_id, revision, time.time(), event, task_id, json.dumps(details, ensure_ascii=False)),
        )


def list_mission_events(mission_id, db_path=None, *, include_usage=False):
    with _conn(db_path) as con:
        rows = con.execute("SELECT * FROM mission_events WHERE mission_id=? AND (? OR event != 'model_usage') ORDER BY seq", (mission_id, include_usage))
        events = [dict(row) for row in rows]
    for event in events:
        event["details"] = json.loads(event.pop("details_json"))
    return events


def _write_flow(con, project_id, data):
    con.execute("INSERT OR REPLACE INTO orchestration(project_id,data) VALUES (?,?)",
                (project_id, json.dumps(data, ensure_ascii=False)))


def save_flow(project_id, data):
    with _conn() as con:
        _write_flow(con, project_id, data)


def load_flows():
    with _conn() as con:
        return {row["project_id"]: json.loads(row["data"])
                for row in con.execute("SELECT project_id,data FROM orchestration")}



def add_attachment_session(owner):
    with _conn() as con:
        con.execute("INSERT INTO attachment_sessions VALUES (?)", (owner,))


def has_attachment_session(owner):
    with _conn() as con:
        return con.execute("SELECT 1 FROM attachment_sessions WHERE owner=?", (owner,)).fetchone() is not None


def _attachment_metadata(row):
    return {key: row[key] for key in ("id", "name", "media_type")}


def store_attachment(*, file_id, project_id, owner, upload_key, name, media_type, content, ttl, quota):
    with _conn() as con:
        con.execute("BEGIN IMMEDIATE")
        now = time.time()
        existing = con.execute(
            "SELECT * FROM attachments WHERE owner=? AND project_id=? AND upload_key=?",
            (owner, project_id, upload_key),
        ).fetchone()
        if existing:
            if existing["name"] != name or existing["content"] != content:
                raise ValueError("La clave de carga ya se usó con otro archivo.")
            if existing["message_id"] is None:
                con.execute("UPDATE attachments SET expires_at=? WHERE id=?", (now + ttl, existing["id"]))
            return _attachment_metadata(existing)
        active = con.execute(
            "SELECT count(*) FROM attachments WHERE owner=? AND message_id IS NULL AND expires_at>?",
            (owner, now),
        ).fetchone()[0]
        if active >= quota:
            raise OverflowError("Hay demasiadas cargas temporales. Retira archivos o espera a que caduquen.")
        con.execute(
            "INSERT INTO attachments VALUES (?,?,?,?,?,?,?,?,NULL,NULL)",
            (file_id, project_id, owner, upload_key, name, media_type, content, now + ttl),
        )
    return {"id": file_id, "name": name, "media_type": media_type}


def discard_attachment(project_id, owner, upload_key):
    with _conn() as con:
        con.execute(
            "DELETE FROM attachments WHERE project_id=? AND owner=? AND upload_key=? AND message_id IS NULL",
            (project_id, owner, upload_key),
        )


def cleanup_attachments(now):
    with _conn() as con:
        return con.execute(
            "DELETE FROM attachments WHERE message_id IS NULL AND expires_at<=?", (now,)
        ).rowcount


def _bind_attachments(con, message, *, owner, ids, mission_id, max_files, **_receipt):
    if not ids:
        return []
    pid = message["project_id"]
    count = con.execute(
        "SELECT count(*) FROM attachments WHERE project_id=? AND mission_id=?", (pid, mission_id)
    ).fetchone()[0]
    if count + len(ids) > max_files or len(set(ids)) != len(ids):
        raise ValueError(f"La misión admite hasta {max_files} adjuntos distintos.")
    result = []
    for file_id in ids:
        row = con.execute(
            """UPDATE attachments SET message_id=?, mission_id=?
               WHERE id=? AND project_id=? AND owner=? AND message_id IS NULL AND expires_at>?
               RETURNING id,name,media_type""",
            (message["id"], mission_id, file_id, pid, owner, time.time()),
        ).fetchone()
        if row is None:
            raise PermissionError("La carga no está disponible para este remitente y proyecto.")
        result.append(_attachment_metadata(row))
    return result


def read_attachment(file_id, *, project_id=None, mission_id=None, owner=None):
    with _conn() as con:
        if owner is not None:
            row = con.execute(
                "SELECT * FROM attachments WHERE id=? AND owner=? AND message_id IS NOT NULL",
                (file_id, owner),
            ).fetchone()
        else:
            row = con.execute(
                "SELECT * FROM attachments WHERE id=? AND project_id=? AND mission_id=?",
                (file_id, project_id, mission_id),
            ).fetchone()
    return dict(row) if row else None


def mission_attachments(project_id, mission_id):
    with _conn() as con:
        return [_attachment_metadata(row) for row in con.execute(
            "SELECT id,name,media_type FROM attachments WHERE project_id=? AND mission_id=? ORDER BY rowid",
            (project_id, mission_id),
        )]


def chat_send_receipt(owner, pid, send_key, fingerprint):
    with _conn() as con:
        row = con.execute(
            "SELECT fingerprint,message FROM chat_send_receipts WHERE owner=? AND project_id=? AND send_key=?",
            (owner, pid, send_key),
        ).fetchone()
    if row is None:
        return None
    if row["fingerprint"] != fingerprint:
        raise ValueError("La clave de envío ya se usó con otro mensaje.")
    return json.loads(row["message"])


def read_flow(project_id):
    with _conn() as con:
        row = con.execute("SELECT data FROM orchestration WHERE project_id=?", (project_id,)).fetchone()
    return json.loads(row["data"]) if row else None
