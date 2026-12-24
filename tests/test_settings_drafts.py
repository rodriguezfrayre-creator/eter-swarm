"""Settings must not lose saved or unsaved data: Gemini key, theme overrides and names."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

import server

ROOT = Path(__file__).resolve().parents[1]


def test_server_wipes_an_omitted_gemini_key(monkeypatch):
    """Contract behind the UI guard. If this fails, the guard in gemini-bridge.js can be relaxed."""
    monkeypatch.setattr(server.hub, "config", {**server.hub.config, "gemini_api_key": "clave-ficticia"})
    monkeypatch.setattr(server, "save_config", lambda _config: None)
    client = TestClient(server.app)
    bridge = client.get("/api/state").json()["antigravity_bridge"]
    assert bridge["gemini_api_configured"] is True
    reply = client.post("/api/supervisor/gemini-key", json={"model": "gemini-2.5-pro"})
    assert reply.status_code == 200
    assert server.hub.config["gemini_api_key"] == ""


def test_page_resources_are_served_without_cache():
    client = TestClient(server.app)
    page = client.get("/").text
    urls = re.findall(r'(?:src|href)="(/static/[^"]+\.(?:js|css)[^"]*)"', page)
    for name in ("identity.js", "theme-studio.js", "gemini-bridge.js", "settings-forms.css"):
        assert any(f"/{name}?" in url for url in urls), name
    for url in urls:
        reply = client.get(url)
        assert reply.status_code == 200, url
        assert "no-store" in reply.headers["cache-control"], url


def test_settings_forms_keep_user_data(tmp_path):
    import pwd

    node = shutil.which("node")
    assert node is not None
    fixture = tmp_path / "state.json"
    fixture.write_text(json.dumps(TestClient(server.app).get("/api/state").json()), encoding="utf-8")
    env = {**os.environ, "SETTINGS_STATE": str(fixture)}
    if not env.get("SWARM_TOOLS"):
        real_tools = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local/share/eter-swarm-tools"
        if (real_tools / "node_modules/jsdom").exists():
            env["SWARM_TOOLS"] = str(real_tools)
    proc = subprocess.run(
        [node, "--experimental-require-module", "--test", str(ROOT / "tests/settings-drafts.test.cjs")],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=120, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
