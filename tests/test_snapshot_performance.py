"""Regression contracts for an in-memory Ollama catalogue; no live provider."""
import asyncio
from unittest.mock import Mock

import pytest

import server


@pytest.fixture
def local_hub(monkeypatch):
    # conftest isolates application imports before collection.
    slot = {"id": 6, "provider": "ollama", "specialty": "local"}
    monkeypatch.setattr(server, "load_config", lambda: {"slots": [slot]})
    monkeypatch.setattr(server.ollama_ops, "_MODEL_CATALOG", [])
    monkeypatch.setattr(server.ollama_ops, "is_game_mode_active", lambda: False)
    hub = server.SwarmHub()
    probe = Mock(side_effect=AssertionError("snapshot must not probe Ollama"))
    monkeypatch.setattr(server.ollama_ops, "list_ollama_models", probe)
    return hub, probe


def test_snapshot_does_not_probe_ollama(local_hub):
    hub, probe = local_hub
    for _ in range(3):
        assert hub.snapshot()["slots"][0]["id"] == 6
    probe.assert_not_called()


def test_cold_snapshot_offers_a_valid_local_fallback(local_hub):
    hub, _ = local_hub
    slot = hub.snapshot()["slots"][0]
    models = slot["available_models"]
    assert models and all(m["slug"] and m["display_name"] for m in models)
    chosen = next(m for m in models if m["slug"] == slot["recommended"]["model"])
    assert chosen["context_window"] > 0
    assert slot["recommended"]["effort"] in chosen["efforts"]
    assert slot["recommended"]["kind"] == "local"


def test_refresh_auth_keeps_successful_catalogue_in_snapshots(local_hub):
    hub, probe = local_hub
    models = [
        {"slug": slug, "display_name": slug, "context_window": 32768,
         "description": "Test model", "default_effort": "medium",
         "efforts": ["low", "medium", "high"]}
        for slug in ("qa-local:latest", "qa-small:latest")
    ]
    probe.side_effect = None
    probe.return_value = models
    asyncio.run(hub.refresh_auth(6))
    probe.assert_called_once_with()
    assert hub.runtimes[6].auth["logged_in"] is True
    probe.reset_mock()
    probe.side_effect = AssertionError("cached catalogue must not trigger a probe")
    for _ in range(2):
        slot = hub.snapshot()["slots"][0]
        assert {m["slug"] for m in slot["available_models"]} == {m["slug"] for m in models}
        assert slot["recommended"]["model"] in {m["slug"] for m in models}
    probe.assert_not_called()


def test_cached_models_are_replaced_after_file_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "PROFILES_DIR", tmp_path)
    path = server.profile_dir(5) / "models_cache.json"
    slot = {"id": 5, "provider": "codex"}
    path.write_text('{"models":[{"slug":"one"}]}')
    assert server.read_slot_models(slot)[0]["slug"] == "one"
    with monkeypatch.context() as m:
        m.setattr(type(path), "read_text", Mock(side_effect=AssertionError("redundant read")))
        assert server.read_slot_models(slot)[0]["slug"] == "one"
    path.write_text('{"models":[{"slug":"updated"}]}')
    assert server.read_slot_models(slot)[0]["slug"] == "updated"
