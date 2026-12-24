"""Synthetic storage regression tests. Never open the user's databases."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

import db
from fairy_jobs import Jobs


def test_connection_closes_and_rolls_back(tmp_path):
    path = tmp_path / 'db.sqlite'
    db.init_db(path)
    with pytest.raises(RuntimeError), db._conn(path) as con:
        con.execute("INSERT INTO orchestration VALUES ('x', '{}')")
        raise RuntimeError('interruption')
    with pytest.raises(sqlite3.ProgrammingError):
        con.execute('SELECT 1')
    with db._conn(path) as reopened:
        assert reopened.execute('SELECT count(*) FROM orchestration').fetchone()[0] == 0


def test_scoped_connections_reused_and_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'db.sqlite')
    db.init_db()
    with db.connection_scope():
        with db._conn() as first:
            first.execute("INSERT INTO orchestration VALUES ('x', '{}')")
        with db.connection_scope(), db._conn() as second:
            assert first is second
    with pytest.raises(sqlite3.ProgrammingError):
        first.execute('SELECT 1')
    assert db.load_flows() == {'x': {}}


def test_job_claim_concurrency_restart_and_terminal_states(tmp_path):
    path = tmp_path / 'jobs.sqlite'
    store = Jobs(path)
    def create(_):
        return Jobs(path).create('owner', 'channel', 'req', 'project', 1, 'test', 'read')
    with ThreadPoolExecutor(max_workers=6) as pool:
        created = list(pool.map(create, range(12)))
    assert sum(fresh for _, fresh in created) == 1
    job = created[0][0]
    def claim(_):
        return Jobs(path).update(job['id'], 'queued', status='running')
    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(claim, range(12))) == 1
    restarted = Jobs(path)
    assert restarted.pending()[0]['status'] == 'running'
    assert restarted.update(job['id'], 'running', status='error', result='Interrupted; no replay')
    assert not restarted.update(job['id'], 'running', status='done')
    with pytest.raises(ValueError):
        restarted.update(job['id'], 'error', status='running')
    assert restarted.update(job['id'], 'error', notified=1)
    assert Jobs(path).pending() == []
    with pytest.raises(RuntimeError):
        store.create('another-owner', 'channel', 'req', 'project', 1, 'test', 'read')


def test_chat_and_flow_commit_together(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'db.sqlite')
    db.init_db()
    db.save_flow('project', {'state': 'WAITING_APPROVAL'})
    with db._conn() as con:
        con.execute("""CREATE TRIGGER reject_chat BEFORE INSERT ON chat_messages
                       BEGIN SELECT RAISE(ABORT, 'synthetic disk failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        db.add_chat_message({'id': 'approval', 'project_id': 'project',
                             'role': 'user', 'content': 'Apruebo'},
                            orchestration={'state': 'EXECUTING'})
    assert db.load_flows()['project']['state'] == 'WAITING_APPROVAL'
    assert db.list_chat_messages('project') == []


def test_scoped_failure_rolls_back_all_writes(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'db.sqlite')
    db.init_db()
    with pytest.raises(RuntimeError), db.connection_scope():
        db.save_flow('one', {'state': 'IDLE'})
        db.save_flow('two', {'state': 'IDLE'})
        raise RuntimeError('synthetic failure')
    assert db.load_flows() == {}


def test_snapshot_reads_one_version_during_concurrent_commit(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'snapshot.sqlite')
    db.init_db()
    with db._conn() as con:
        con.execute('PRAGMA journal_mode=WAL')
    db.save_flow('project', {'revision': 1})
    with db.connection_scope():
        assert db.load_flows()['project']['revision'] == 1
        # An independent connection models another writer, outside this scope.
        with db._conn(db.DB_PATH) as writer:
            writer.execute("UPDATE orchestration SET data = ? WHERE project_id = ?",
                           ('{"revision": 2}', 'project'))
        assert db.load_flows()['project']['revision'] == 1
    assert db.load_flows()['project']['revision'] == 2
