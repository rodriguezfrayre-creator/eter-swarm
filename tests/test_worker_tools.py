import os
from pathlib import Path

import pytest

import worker_tools


@pytest.fixture
def kit(tmp_path, monkeypatch):
    root = tmp_path / "tool kit"
    monkeypatch.setattr(worker_tools, "TOOL_HOME", root)
    for folder in ("bin", "node_modules/.bin", "python/bin"):
        (root / folder).mkdir(parents=True)
    (root / "python/bin/python").touch()
    return root


@pytest.mark.parametrize("local", [True, False])
def test_project_environment(kit, tmp_path, local):
    base = {"PATH": "/usr/bin:/bin", "VIRTUAL_ENV": "/other", "NODE_PATH": "/extra"}
    project = tmp_path / "project"
    if local:
        (project / ".venv/bin").mkdir(parents=True)
        (project / ".venv/bin/python").touch()
    env = worker_tools.environment(project, base)
    venv = project / ".venv" if local else kit / "python"
    assert env["VIRTUAL_ENV"] == str(venv)
    assert env["PATH"].split(os.pathsep)[:3] == [
        str(kit / "bin"), str(kit / "node_modules/.bin"), str(venv / "bin")
    ]
    assert env["NODE_PATH"] == str(kit / "node_modules") + ":/extra"
    assert env["PLAYWRIGHT_BROWSERS_PATH"] == str(kit / "browsers")
    assert worker_tools.environment(project, env) == env
    assert base["VIRTUAL_ENV"] == "/other" and base["PATH"] == "/usr/bin:/bin"


def test_service_quality_check_uses_installed_node(kit, tmp_path, monkeypatch):
    from server import run_quality_gates

    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    node = kit / "node_modules/.bin/node"
    node.write_text("#!/bin/sh\necho kit-node\n")
    node.chmod(0o755)
    result, = run_quality_gates(tmp_path, ["node --version"])
    assert result["ok"] and result["output"] == "kit-node"


def test_ui_instructions_are_specific_to_studio(tmp_path):
    assert "static/app.js" not in worker_tools.guidance(str(tmp_path), False)
    project = str(Path(__file__).resolve().parents[1])
    offline = worker_tools.guidance(project, False)
    assert "static/app.js" in offline and "swarm-check test" in offline
    assert "swarm-check browser" not in offline
    assert "swarm-check browser" in worker_tools.guidance(project, True)
