"""SQLite persistence layer for .eter Swarm (runs, token totals, and Kanban tasks)."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

DB_PATH = Path.home() / ".config" / "eter-swarm" / "swarm.db"


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    return con


def init_db() -> None:
    with _conn() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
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
                prompt TEXT,
                last_message TEXT,
                started_at REAL,
                finished_at REAL
            );
            CREATE TABLE IF NOT EXISTS kanban_tasks (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                prompt TEXT NOT NULL,
                column_name TEXT NOT NULL DEFAULT 'backlog',
                slot_id INTEGER NOT NULL DEFAULT 1,
                cwd TEXT NOT NULL,
                use_worktree INTEGER NOT NULL DEFAULT 1,
                run_id TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            """
        )


def save_run(rec: dict[str, Any]) -> None:
    with _conn() as con:
        con.execute(
            """
            INSERT OR REPLACE INTO runs (
                run_id, mission_id, slot_id, thread_id, model, effort, routing_reason,
                status, exit_code, input_tokens, output_tokens, cwd,
                worktree_path, worktree_branch, prompt, last_message, started_at, finished_at
            ) VALUES (
                :run_id, :mission_id, :slot_id, :thread_id, :model, :effort, :routing_reason,
                :status, :exit_code, :input_tokens, :output_tokens, :cwd,
                :worktree_path, :worktree_branch, :prompt, :last_message, :started_at, :finished_at
            )
            """,
            rec,
        )


def get_slot_totals() -> dict[int, dict[str, int]]:
    out: dict[int, dict[str, int]] = {}
    with _conn() as con:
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


def get_latest_runs_by_slot() -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    with _conn() as con:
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


def get_recent_runs(limit: int = 30) -> list[dict[str, Any]]:
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def list_kanban() -> list[dict[str, Any]]:
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM kanban_tasks ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def upsert_kanban(task: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    task.setdefault("created_at", now)
    task["updated_at"] = now
    with _conn() as con:
        con.execute(
            """
            INSERT OR REPLACE INTO kanban_tasks (
                id, title, prompt, column_name, slot_id, cwd, use_worktree, run_id, created_at, updated_at
            ) VALUES (
                :id, :title, :prompt, :column_name, :slot_id, :cwd, :use_worktree, :run_id, :created_at, :updated_at
            )
            """,
            task,
        )
    return task


def update_kanban_fields(task_id: str, **fields: Any) -> dict[str, Any] | None:
    if not fields:
        return None
    fields["updated_at"] = time.time()
    sets = ", ".join(f"{k} = :{k}" for k in fields)
    fields["id"] = task_id
    with _conn() as con:
        con.execute(f"UPDATE kanban_tasks SET {sets} WHERE id = :id", fields)
        row = con.execute("SELECT * FROM kanban_tasks WHERE id = ?", (task_id,)).fetchone()
    return dict(row) if row else None


def delete_kanban(task_id: str) -> None:
    with _conn() as con:
        con.execute("DELETE FROM kanban_tasks WHERE id = ?", (task_id,))
