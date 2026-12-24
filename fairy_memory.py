"""Persistent, small facts for Fairy, indexed with SQLite FTS5."""
from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path.home() / ".config/eter-swarm/fairy_memory.db"


@contextmanager
def _connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS facts (
                    key TEXT PRIMARY KEY, category TEXT NOT NULL,
                    content TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(
                    key, category, content, content='facts', content_rowid='rowid',
                    tokenize='unicode61 remove_diacritics 2'
                );
                CREATE TRIGGER IF NOT EXISTS facts_insert AFTER INSERT ON facts BEGIN
                    INSERT INTO facts_fts(rowid, key, category, content)
                    VALUES (new.rowid, new.key, new.category, new.content);
                END;
                CREATE TRIGGER IF NOT EXISTS facts_delete AFTER DELETE ON facts BEGIN
                    INSERT INTO facts_fts(facts_fts, rowid, key, category, content)
                    VALUES ('delete', old.rowid, old.key, old.category, old.content);
                END;
                CREATE TRIGGER IF NOT EXISTS facts_update AFTER UPDATE ON facts BEGIN
                    INSERT INTO facts_fts(facts_fts, rowid, key, category, content)
                    VALUES ('delete', old.rowid, old.key, old.category, old.content);
                    INSERT INTO facts_fts(rowid, key, category, content)
                    VALUES (new.rowid, new.key, new.category, new.content);
                END;
            """)
            yield conn
    finally:
        conn.close()


def remember_fact(key: str, content: str, category: str = "general") -> dict:
    key, content, category = key.strip(), content.strip(), category.strip() or "general"
    if not key or not content:
        raise ValueError("key y content no pueden estar vacíos")
    with _connection() as conn:
        conn.execute("""
            INSERT INTO facts(key, category, content, updated_at)
            VALUES (?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            ON CONFLICT(key) DO UPDATE SET category=excluded.category,
                content=excluded.content, updated_at=excluded.updated_at
        """, (key, category, content))
        return dict(conn.execute("SELECT * FROM facts WHERE key=?", (key,)).fetchone())


def recall_facts(query: str, limit: int = 5) -> list[dict]:
    # Quote individual tokens so user prose cannot become FTS query syntax.
    tokens = list(dict.fromkeys(re.findall(r"\w+", query, re.UNICODE)))[:32]
    limit = min(max(int(limit), 0), 20)
    if not tokens or not limit:
        return []
    match = " OR ".join('"' + token + '"' for token in tokens)
    with _connection() as conn:
        return [dict(row) for row in conn.execute("""
            SELECT facts.* FROM facts_fts JOIN facts ON facts.rowid=facts_fts.rowid
            WHERE facts_fts MATCH ? ORDER BY bm25(facts_fts), facts.updated_at DESC
            LIMIT ?
        """, (match, limit))]


def forget_fact(key: str) -> bool:
    with _connection() as conn:
        return conn.execute("DELETE FROM facts WHERE key=?", (key,)).rowcount > 0
