"""Recovery must include committed WAL rows and reject corrupt backups."""
import json
import sqlite3
from contextlib import closing

import pytest

from tools.recovery_snapshot import restore, snapshot


def test_live_wal_backup_and_isolated_restore(tmp_path):
    database = tmp_path / "live.sqlite"
    config = tmp_path / "config.json"
    config.write_text('{"model":"synthetic","enabled":true}')
    with closing(sqlite3.connect(database)) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA wal_autocheckpoint=0")
        con.execute("PRAGMA user_version=7")
        con.execute("CREATE TABLE messages(id INTEGER PRIMARY KEY, body TEXT)")
        con.execute("INSERT INTO messages(body) VALUES (?)", ("conversación 🌱",))
        con.commit()
        assert database.with_name(database.name + "-wal").stat().st_size > 0
        backup = tmp_path / "backup"
        snapshot([database, config], backup)
        assert (backup / "VERIFIED").is_file()
        restored = tmp_path / "restored"
        restore(backup, restored)
        with closing(sqlite3.connect(restored / "0000.payload")) as recovered:
            assert recovered.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert recovered.execute("PRAGMA user_version").fetchone() == (7,)
            assert recovered.execute("SELECT body FROM messages").fetchall() == [("conversación 🌱",)]
        assert json.loads((restored / "0001.payload").read_text()) == json.loads(config.read_text())
        with pytest.raises(FileExistsError):
            restore(backup, restored)
        assert con.execute("SELECT count(*) FROM messages").fetchone() == (1,)


@pytest.mark.parametrize("filename", ["0000.payload", "manifest.json"])
def test_corruption_rejected_before_restore(tmp_path, filename):
    source = tmp_path / "config.json"
    source.write_text("{}")
    backup = tmp_path / "backup"
    snapshot([source], backup)
    (backup / filename).write_text("corrupt")
    destination = tmp_path / "restored"
    with pytest.raises(ValueError, match="checksum"):
        restore(backup, destination)
    assert not destination.exists()


def test_sidecars_are_rejected(tmp_path):
    sidecar = tmp_path / "db-wal"
    sidecar.write_bytes(b"not an independent backup")
    backup = tmp_path / "backup"
    with pytest.raises(ValueError, match="sidecars"):
        snapshot([sidecar], backup)
    assert not (backup / "VERIFIED").exists()
