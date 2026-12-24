"""Quota reset regressions for session readings and unchanged cache entries."""
import json
from pathlib import Path

import pytest

import server


@pytest.fixture
def quota_session(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setattr(server, "PROFILES_DIR", tmp_path)
    monkeypatch.setattr(server, "_QUOTA_CACHE", {})
    session = tmp_path / "slot-1" / "sessions" / "2026" / "12" / "13" / "rollout.jsonl"
    session.parent.mkdir(parents=True)
    return session


def write_quota(session: Path, primary_reset, secondary_reset) -> None:
    session.write_text(json.dumps({"payload": {"rate_limits": {
        "primary": {"used_percent": 91.0, "resets_at": primary_reset},
        "secondary": {"used_percent": 60.0, "resets_at": secondary_reset},
    }}}) + "\n", encoding="utf-8")


def test_elapsed_primary_reset_from_disk(quota_session, monkeypatch) -> None:
    write_quota(quota_session, "999", 2000)
    monkeypatch.setattr(server.time, "time", lambda: 1000.0)

    quota = server.read_slot_quota({"id": 1, "provider": "codex"})

    assert quota["primary_used"] == 0.0
    assert quota["primary_free"] == 100.0
    assert quota["secondary_free"] == 40.0
    assert quota["label"] == "5h: 100% · 7d: 40%"
    assert quota["primary_resets_at"] == 999.0
    assert quota["secondary_resets_at"] == 2000.0
    assert server._QUOTA_CACHE[1][1]["primary_free"] == 9.0


def test_cached_quota_resets_without_mtime_change(quota_session, monkeypatch) -> None:
    write_quota(quota_session, 1000, 2000)
    monkeypatch.setattr(server.time, "time", lambda: 999.0)
    initial = server.read_slot_quota({"id": 1, "provider": "codex"})
    mtime, raw_result = server._QUOTA_CACHE[1]
    assert initial["primary_free"] == 9.0
    assert initial["secondary_free"] == 40.0
    raw_result["primary_reset_pending"] = True

    def unexpected_read(*args, **kwargs):
        pytest.fail("An unchanged session must be read from the quota cache")

    monkeypatch.setattr(Path, "read_text", unexpected_read)
    monkeypatch.setattr(server.time, "time", lambda: 1001.0)
    quota = server.read_slot_quota({"id": 1, "provider": "codex"})
    assert quota["primary_free"] == 100.0
    assert quota["primary_used"] == 0.0
    assert quota["secondary_free"] == 40.0
    assert quota["label"] == "5h: 100% · 7d: 40%"
    assert not quota.get("primary_reset_pending")

    monkeypatch.setattr(server.time, "time", lambda: 2000.0)
    quota = server.read_slot_quota({"id": 1, "provider": "codex"})
    assert quota["secondary_free"] == 100.0
    assert quota["secondary_used"] == 0.0
    assert quota["label"] == "5h: 100% · 7d: 100%"
    assert quota_session.stat().st_mtime == mtime
    assert raw_result["primary_free"] == 9.0
    assert raw_result["secondary_free"] == 40.0
    assert initial["primary_free"] == 9.0


def test_missing_reset_times_preserve_usage(quota_session, monkeypatch) -> None:
    write_quota(quota_session, None, None)
    monkeypatch.setattr(server.time, "time", lambda: 1000.0)

    quota = server.read_slot_quota({"id": 1, "provider": "codex"})

    assert quota["primary_free"] == 9.0
    assert quota["secondary_free"] == 40.0
    assert quota["primary_resets_at"] is None
    assert quota["secondary_resets_at"] is None
    assert quota["label"] == "5h: 9% · 7d: 40%"


@pytest.mark.parametrize("padding", [0, 65500, 131072])
def test_quota_survives_partial_record_and_block_boundary(quota_session, padding):
    write_quota(quota_session, None, None)
    with quota_session.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"text": "x" * padding}) + '\n{"rate_limits":')
    assert server.read_slot_quota({"id": 1})["primary_free"] == 9.0


def test_dashboard_reuses_scan_but_routing_always_sees_new_sessions(quota_session, monkeypatch):
    slot = {"id": 1}
    monkeypatch.setattr(server, "_QUOTA_SCANS", {})
    monkeypatch.setattr(server.time, "monotonic", lambda: 100.0)
    write_quota(quota_session, None, None)
    assert server.read_slot_quota(slot, dashboard=True)["primary_free"] == 9.0
    with monkeypatch.context() as m:
        m.setattr(Path, "glob", lambda *args: pytest.fail("Repeated session scan"))
        assert server.read_slot_quota(slot, dashboard=True)["primary_free"] == 9.0
    quota_session.unlink()
    assert not server.read_slot_quota(slot)["available"]
    write_quota(quota_session, None, None)
    monkeypatch.setattr(server.time, "monotonic", lambda: 102.0)
    assert server.read_slot_quota(slot, dashboard=True)["available"]
