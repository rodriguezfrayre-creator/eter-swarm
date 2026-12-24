"""Thread-safe, file-backed job storage."""
import sqlite3
import time
import uuid
from contextlib import contextmanager
from typing import ClassVar


class Jobs:
    _transitions: ClassVar[dict[str, set[str]]] = {
        'queued': {'queued', 'running', 'cancelled', 'error'},
        'running': {'running', 'done', 'error', 'cancelled'},
        'done': {'done'}, 'error': {'error'}, 'cancelled': {'cancelled'},
    }
    _fields = frozenset({'status', 'run_id', 'result', 'notified', 'slot'})

    def __init__(self, path):
        self.path = path
        with self._connection() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, channel TEXT NOT NULL,
                request_id TEXT NOT NULL UNIQUE, project TEXT NOT NULL,
                slot INTEGER NOT NULL, prompt TEXT, mode TEXT,
                status TEXT NOT NULL DEFAULT 'queued'
                    CHECK(status IN ('queued','running','done','error','cancelled')),
                run_id TEXT, result TEXT, created REAL NOT NULL,
                updated REAL NOT NULL, notified INTEGER NOT NULL DEFAULT 0
            )''')

    @contextmanager
    def _connection(self):
        db = None
        try:
            db = sqlite3.connect(self.path, timeout=30)
            db.row_factory = sqlite3.Row
            with db:
                yield db
        except Exception:  # noqa: BLE001 - hide storage details from callers
            raise RuntimeError('Job storage operation failed') from None
        finally:
            if db is not None:
                db.close()

    def create(self, owner, channel, request_id, project, slot, prompt, mode):
        with self._connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM jobs WHERE request_id = ?',
                             (request_id,)).fetchone()
            if row is not None:
                if (row['owner'], row['channel'], row['project']) != (owner, channel, project):
                    raise ValueError('Request identity conflict')
                return dict(row), False
            while True:
                job_id = uuid.uuid4().hex[:10]
                if db.execute('SELECT 1 FROM jobs WHERE id = ?',
                              (job_id,)).fetchone() is None:
                    break
            now = time.time()
            db.execute('''INSERT INTO jobs
                (id, owner, channel, request_id, project, slot, prompt, mode,
                 created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (job_id, owner, channel, request_id, project, slot, prompt,
                 mode, now, now))
            row = db.execute('SELECT * FROM jobs WHERE id = ?',
                             (job_id,)).fetchone()
            return dict(row), True

    def get(self, id):
        with self._connection() as db:
            row = db.execute('SELECT * FROM jobs WHERE id = ?', (id,)).fetchone()
            return dict(row) if row is not None else None

    def list(self, owner=None, limit=30):
        with self._connection() as db:
            where = '' if owner is None else ' WHERE owner = ?'
            args = (limit,) if owner is None else (owner, limit)
            return [dict(row) for row in db.execute(
                'SELECT * FROM jobs' + where +
                ' ORDER BY created DESC, rowid DESC LIMIT ?', args)]

    def pending(self):
        with self._connection() as db:
            return [dict(row) for row in db.execute('''SELECT * FROM jobs
                WHERE status IN ('queued', 'running') OR
                (status IN ('done', 'error', 'cancelled') AND notified = 0)
                ORDER BY created DESC, rowid DESC''')]

    def update(self, id, expected, **fields):
        if not fields or not self._fields.issuperset(fields):
            raise ValueError('Invalid job update fields')
        if expected not in self._transitions or fields.get('status', expected) not in self._transitions[expected]:
            raise ValueError('Invalid job state transition')
        with self._connection() as db:
            assignments = ', '.join(name + ' = ?' for name in fields)
            cursor = db.execute(
                'UPDATE jobs SET ' + assignments +
                ', updated = ? WHERE id = ? AND status = ?',
                (*fields.values(), time.time(), id, expected))
            return cursor.rowcount == 1
