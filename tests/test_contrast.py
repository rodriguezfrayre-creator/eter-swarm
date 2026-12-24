"""Readable colors, untouched user values and a visible mission status on mobile."""
import os
import pwd
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(os.environ.get("SWARM_TOOLS") or Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local/share/eter-swarm-tools")


def run_node(*args):
    node = shutil.which("node")
    assert node is not None
    proc = subprocess.run([node, *args], cwd=ROOT, env={**os.environ, "SWARM_TOOLS": str(TOOLS)},
                          capture_output=True, text=True, timeout=240, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_derived_colors_are_readable():
    run_node("--test", "tests/readable-colors.test.cjs")


@pytest.mark.skipif(not list(TOOLS.glob("browsers/chromium*")), reason="Chromium no está instalado")
def test_page_is_readable_in_chromium():
    run_node("tests/contrast-browser.cjs")
