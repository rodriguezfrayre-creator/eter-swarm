"""SQLite persistence layer for .eter Swarm (Projects, Runs, Kanban DAG, and Pipelines)."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

DB_PATH = Path.home() / ".config" / "eter-swarm" / "swarm.db"
DEFAULT_PROJECT_ID = "eter-swarm"


def _conn(db_path: Path | None = None) -> sqlite3.Connection:
    target = db_path or DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(target))
    con.row_factory = sqlite3.Row
    return con


def init_db(db_path: Path | None = None, default_cwd: str | None = None) -> None:
    with _conn(db_path) as con:
        con.executescript(
            """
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
        con.execute("DELETE FROM projects WHERE id = ?", (project_id,))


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
    out: dict[int, dict[str, int]] = {}
    with _conn(db_path) as con:
        rows = con.execute(
            """
            SELECT slot_id,
                   COUNT(*) AS runs,
                   COALESCE(SUM(input_tokens), 0) AS in_tok,
                   COALESCE(SUM(output_tokens), 0) AS out_tok
            FROM runs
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


def get_recent_runs(limit: int = 30, project_id: str | None = None, db_path: Path | None = None) -> list[dict[str, Any]]:
    with _conn(db_path) as con:
        if project_id:
            rows = con.execute(
                "SELECT * FROM runs WHERE project_id = ? ORDER BY started_at DESC LIMIT ?", (project_id, limit)
            ).fetchall()
        else:
            rows = con.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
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


def add_chat_message(msg: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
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
        con.execute(
            """
            INSERT OR REPLACE INTO chat_messages (
                id, project_id, role, slot_id, model, effort, content, sources_json, images_json, learned_id, cognitive_mode, created_at
            ) VALUES (
                :id, :project_id, :role, :slot_id, :model, :effort, :content, :sources_json, :images_json, :learned_id, :cognitive_mode, :created_at
            )
            """,
            rec,
        )
    out = dict(rec)
    out["sources"] = sources
    out["images"] = images
    return out


def list_chat_messages(project_id: str, limit: int = 80, db_path: Path | None = None) -> list[dict[str, Any]]:
    with _conn(db_path) as con:
        rows = con.execute(
            "SELECT * FROM chat_messages WHERE project_id = ? ORDER BY created_at ASC LIMIT ?",
            (project_id, limit),
        ).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        try:
            item["sources"] = json.loads(item.get("sources_json") or "[]")
        except ValueError:
            item["sources"] = []
        try:
            item["images"] = json.loads(item.get("images_json") or "[]")
        except ValueError:
            item["images"] = []
        out.append(item)
    return out


def clear_chat_messages(project_id: str, db_path: Path | None = None) -> None:
    with _conn(db_path) as con:
        con.execute("DELETE FROM chat_messages WHERE project_id = ?", (project_id,))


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


def list_supervisor_inbox(limit: int = 30, only_pending: bool = False, db_path: Path | None = None) -> list[dict[str, Any]]:
    with _conn(db_path) as con:
        if only_pending:
            rows = con.execute(
                "SELECT * FROM supervisor_inbox WHERE status = 'pending' ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM supervisor_inbox ORDER BY created_at DESC LIMIT ?",
                (limit,),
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


