"""Claude Code in the Squad panel: backend data and active-page unit sheet."""
import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

import chat_access
import hierarchy_provider
import server

ROOT = Path(__file__).resolve().parents[1]


def squad(state):
    return state["slots"] + state["external_units"]


def test_state_lists_claude_with_same_fields_as_other_units(monkeypatch):
    monkeypatch.setattr(hierarchy_provider, "oc_terminal_available", lambda: True)
    monkeypatch.setattr(chat_access, "_last_status", None)
    state = TestClient(server.app).get("/api/state").json()
    units = squad(state)
    claude = next(u for u in units if u["id"] == chat_access.CLAUDE)
    reference = next(u for u in units if u["id"] == 3)
    assert set(claude) == set(reference)
    assert set(claude["runtime"]) == set(reference["runtime"])
    assert {k: claude[k] for k in ("code", "name", "role", "provider")} == {
        "code": "UNIT-08", "name": "Claude Code",
        "role": "Código, archivos y pruebas con terminal", "provider": "claude"}
    # Same capabilities claude_turn() enforces: mandatory isolated terminal,
    # write/network only when the mission approves them.
    assert claude["access"] == {"write": True, "network": True, "terminal": True, "per_mission": True}
    for unit in state["slots"]:
        assert set(unit["access"]) == set(claude["access"])
    # Displaying Claude must not make it a configurable slot or routable slot.
    assert chat_access.CLAUDE not in {s["id"] for s in state["slots"]}
    assert chat_access.CLAUDE not in {s["id"] for s in server.hub.config["slots"]}
    assert TestClient(server.app).get(f"/api/slots/{chat_access.CLAUDE}/diff").status_code == 404


def test_claude_terminal_access_follows_real_terminal(monkeypatch):
    monkeypatch.setattr(hierarchy_provider, "oc_terminal_available", lambda: False)
    claude = server.hub.snapshot()["external_units"][0]
    assert claude["access"]["terminal"] is False


def test_claude_session_comes_from_real_status_reading(monkeypatch):
    monkeypatch.setattr(chat_access, "_last_status", None)
    assert server.hub.snapshot()["external_units"][0]["runtime"]["auth"]["checked"] is False
    monkeypatch.setattr(chat_access.os, "access", lambda *_: True)
    out = json.dumps({"loggedIn": True, "authMethod": "claude.ai"}).encode()
    monkeypatch.setattr(chat_access, "_run", AsyncMock(return_value=(0, out)))
    assert asyncio.run(chat_access.claude_status())["connected"] is True
    auth = server.hub.snapshot()["external_units"][0]["runtime"]["auth"]
    assert auth["checked"] is True and auth["logged_in"] is True


def test_active_page_opens_claude_sheet(monkeypatch, tmp_path):
    import pwd

    node = shutil.which("node")
    assert node is not None
    monkeypatch.setattr(hierarchy_provider, "oc_terminal_available", lambda: True)
    # Module-level cache: earlier tests may have stored a fake status reading.
    monkeypatch.setattr(chat_access, "_last_status", None)
    state = TestClient(server.app).get("/api/state").json()
    fixture = tmp_path / "state.json"
    fixture.write_text(json.dumps(state), encoding="utf-8")
    env = {**os.environ, "SQUAD_STATE": str(fixture)}
    if not env.get("SWARM_TOOLS"):
        real_tools = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local/share/eter-swarm-tools"
        if (real_tools / "node_modules/jsdom").exists():
            env["SWARM_TOOLS"] = str(real_tools)
    proc = subprocess.run([node, "--experimental-require-module", "--test", str(ROOT / "tests/squad-claude.test.cjs")],
                          cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_claude_identity_is_persistent_and_cosmetic(monkeypatch, tmp_path):
    import minion_routines

    monkeypatch.setattr(server, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(server.hub, "config", dict(server.hub.config))
    client = TestClient(server.app)
    values = {"name": "Claudio", "handle": "@Clau", "role": "Revisión"}
    path = "/api/branding/claude"
    assert client.patch(path, json={**values, "model": "other"}).status_code == 422
    assert client.patch(path, json={**values, "handle": "@astra"}).status_code == 409
    assert client.patch(path, json=values).status_code == 200
    server.hub.config = server.load_config()
    unit = server.hub.snapshot()["external_units"][0]
    assert (unit["name"], unit["role"], unit["handle"]) == ("Claudio", "Revisión", "clau")
    assert minion_routines.identity(server.hub, 8)["name"] == "Claudio"
    assert chat_access.CLAUDE_UNIT["name"] == "Claude Code"
    assert all(s["id"] != 8 for s in server.hub.config["slots"])
