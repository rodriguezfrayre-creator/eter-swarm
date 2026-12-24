"""Install pinned browser tooling independently of project dependencies (Linux x64)."""
import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEST = Path.home() / ".local/share/eter-swarm-tools"


def main():
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SystemExit("Este instalador requiere Linux x86_64.")
    env = dict(os.environ)
    env["PATH"] = f"{Path.home()}/.local/bin:" + env.get("PATH", os.defpath)
    env["PLAYWRIGHT_BROWSERS_PATH"] = str(DEST / "browsers")
    DEST.mkdir(parents=True, exist_ok=True)
    package = DEST / "package.json"
    if package.exists() and json.loads(package.read_text())["name"] != "eter-swarm-tools":
        raise SystemExit("La carpeta de herramientas pertenece a otro paquete.")
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(ROOT / "web" / name, DEST / name)
    subprocess.run(["npm", "ci", "--ignore-scripts", "--no-fund", "--no-audit"],
                   env=env, cwd=DEST, check=True)
    env["PATH"] = str(DEST / "node_modules/.bin") + ":" + env["PATH"]
    subprocess.run(["playwright", "install", "--only-shell", "chromium"],
                   env=env, cwd=DEST, check=True)
    # Don't alter the project's .venv or the system interpreter.
    subprocess.run(["uv", "sync", "--locked", "--inexact", "--group", "dev",
                    "--python", "3.12", "--project", str(ROOT.parent)],
                   env=dict(env, UV_PROJECT_ENVIRONMENT=str(DEST / "python")), check=True)
    env["PATH"] = str(DEST / "python/bin") + ":" + env["PATH"]
    (DEST / "bin").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "swarm-check.cjs", DEST / "bin/swarm-check")
    subprocess.run([str(DEST / "bin/swarm-check"), "doctor"], env=env, check=True)


if __name__ == "__main__":
    main()
