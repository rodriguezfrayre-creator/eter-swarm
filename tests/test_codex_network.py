"""Studio Chat must enforce the selected sandbox on new and resumed turns."""
import pytest

import server


@pytest.mark.parametrize("thread", [None, "existing-thread"])
@pytest.mark.parametrize("mode,project,directory,enabled", [
    ("workspace-write", "recipes", "recipes", True),
    ("workspace-write", "other", "recipes", False),
    ("workspace-write", "recipes", "recipes-copy", False),
    ("read-only", "recipes", "recipes", False),
])
def test_codex_launch(tmp_path, thread, mode, project, directory, enabled):
    config = {"codex_network_projects": {"recipes": str(tmp_path / "recipes")}}
    cwd = tmp_path / directory
    cmd = server.codex_command(config, project, cwd, mode, tmp_path / "last.md",
                               "model", "high", ["img.jpg"], thread, False)
    assert cmd[:6] == [server.CODEX_BIN, "exec", "-C", str(cwd), "-s", mode]
    assert (cmd[6] == "resume") == bool(thread)
    assert ("sandbox_workspace_write.network_access=true" in cmd) is enabled
    assert cmd[cmd.index("-m") + 1] == "model"
    assert 'model_reasoning_effort="high"' in cmd
    assert cmd[cmd.index("-i"):] == ["-i", "img.jpg"] + ([thread] if thread else []) + ["-"]


@pytest.mark.parametrize("config", [{}, {"codex_network_projects": True}])
def test_network_requires_explicit_configuration(tmp_path, config):
    cmd = server.codex_command(config, "recipes", tmp_path, "workspace-write",
                               tmp_path / "last.md", "", "", [], None, False)
    assert not any("network_access" in arg for arg in cmd)
