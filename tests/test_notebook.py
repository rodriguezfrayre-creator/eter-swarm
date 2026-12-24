"""Ejecuta la regresión del Cuaderno (Notebook) con DOM simulado, sin tocar el Swarm real."""
import os
import pwd
import shutil
import subprocess
from pathlib import Path


def test_notebook_panel_regression():
    node = shutil.which("node")
    assert node
    env = os.environ.copy()
    tools = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local/share/eter-swarm-tools"
    env.setdefault("SWARM_TOOLS", str(tools))
    proc = subprocess.run(
        [node, "--experimental-require-module", "--test", "tests/notebook.test.cjs"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
