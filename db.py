"""SQLite persistence layer for .eter Swarm (runs, token totals, Kanban, and Pipelines)."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

DB_PATH = Path.home() / ".config" / "eter-swarm" / "swarm.db"


def _conn(db_path: Path | None = None) -> sqlite3.Connection:
    target = db_path or DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(target))
    con.row_factory = sqlite3.Row
    return con


def init_db(db_path: Path | None = None) -> None:
    with _conn(db_path) as con:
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
                base_sha TEXT,
                quality_gates_json TEXT,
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
            CREATE TABLE IF NOT EXISTS pipelines (
                id TEXT PRIMARY KEY,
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
            """
        )
        # Safe forward migration for existing swarm.db
        cols = {r["name"] for r in con.execute("PRAGMA table_info(runs)").fetchall()}
        if "base_sha" not in cols:
            con.execute("ALTER TABLE runs ADD COLUMN base_sha TEXT")
        if "quality_gates_json" not in cols:
            con.execute("ALTER TABLE runs ADD COLUMN quality_gates_json TEXT")


def save_run(rec: dict[str, Any], db_path: Path | None = None) -> None:
    rec.setdefault("base_sha", None)
    rec.setdefault("quality_gates_json", None)
    with _conn(db_path) as con:
        con.execute(
            """
            INSERT OR REPLACE INTO runs (
                run_id, mission_id, slot_id, thread_id, model, effort, routing_reason,
                status, exit_code, input_tokens, output_tokens, cwd,
                worktree_path, worktree_branch, base_sha, quality_gates_json,
                prompt, last_message, started_at, finished_at
            ) VALUES (
                :run_id, :mission_id, :slot_id, :thread_id, :model, :effort, :routing_reason,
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


def get_recent_runs(limit: int = 30, db_path: Path | None = None) -> list[dict[str, Any]]:
    with _conn(db_path) as con:
        rows = con.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def list_kanban(db_path: Path | None = None) -> list[dict[str, Any]]:
    with _conn(db_path) as con:
        rows = con.execute("SELECT * FROM kanban_tasks ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]


def upsert_kanban(task: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    now = time.time()
    task.setdefault("created_at", now)
    task["updated_at"] = now
    with _conn(db_path) as con:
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


def save_pipeline(pipe: dict[str, Any], db_path: Path | None = None) -> None:
    rec = {
        "id": pipe["id"],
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
                id, title, goal, cwd, status, stage, qa_verdict, repair_rounds,
                planner_slot, builder_slot, qa_slot, quality_gates_json, summary, started_at, finished_at
            ) VALUES (
                :id, :title, :goal, :cwd, :status, :stage, :qa_verdict, :repair_rounds,
                :planner_slot, :builder_slot, :qa_slot, :quality_gates_json, :summary, :started_at, :finished_at
            )
            """,
            rec,
        )


def list_pipelines(limit: int = 15, db_path: Path | None = None) -> list[dict[str, Any]]:
    with _conn(db_path) as con:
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
