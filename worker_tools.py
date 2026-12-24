"""One toolchain for service workers, project previews and manual checks."""
from __future__ import annotations

import os
from pathlib import Path

STUDIO = Path(__file__).resolve().parent
TOOL_HOME = Path.home() / ".local" / "share" / "eter-swarm-tools"


def environment(project: Path, base: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    project = project.resolve()
    modules = TOOL_HOME / "node_modules"
    roots = [TOOL_HOME / "bin", modules / ".bin"]
    # Prefer the project's own interpreter without inheriting a different active venv.
    env.pop("VIRTUAL_ENV", None)
    venv = project / ".venv"
    if not (venv / "bin/python").is_file():
        venv = TOOL_HOME / "python"
    if (venv / "bin/python").is_file():
        env["VIRTUAL_ENV"] = str(venv)
        roots.append(venv / "bin")
    roots += [Path.home() / ".local/bin", Path.home() / ".opencode/bin"]
    paths = [str(p) for p in roots if p.is_dir()]
    paths.extend(p for p in env.get("PATH", os.defpath).split(os.pathsep) if p)
    env["PATH"] = os.pathsep.join(dict.fromkeys(paths))
    env["PWD"] = str(project)
    if modules.is_dir():
        env["NODE_PATH"] = os.pathsep.join(dict.fromkeys(
            [str(modules), *filter(None, env.get("NODE_PATH", "").split(os.pathsep))]))
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(TOOL_HOME / "browsers")
    return env


def studio_project(cwd: str) -> bool:
    root = Path(cwd)
    return all((root / f).is_file() for f in
               ("server.py", "hierarchy.py", "static/app.js", "static/index.html"))


def guidance(cwd: str, network: bool) -> str:
    extra = (
        " También hay `grim` para capturas de pantalla del PC (guarda PNG en la carpeta de entrega si el usuario pide captura del escritorio)."
        + (" Con red autorizada, `gh` (GitHub CLI) y `git` están autenticados para consultar repos, crear ramas, commits, push o PRs cuando la tarea lo pida." if network else "")
    )
    if not studio_project(cwd):
        return ("Elige las pruebas del proyecto actual. Hay Node, npm, pnpm, TypeScript, Playwright, "
                "Python y uv. Consulta swarm-check doctor. Respeta el gestor y el entorno del proyecto." + extra)
    return (
        "Este proyecto es el propio Swarm. La página activa parte de static/index.html, static/app.js "
        "y sus recursos enlazados. static/frontend es un prototipo separado. Para cambios de interfaz "
        "edita lo que carga la página real y verifica el resultado con swarm-check ui. "
        "Hay Node, npm, pnpm, TypeScript, Playwright y un entorno Python con pytest y Ruff. "
        + ("Con red autorizada ejecuta también swarm-check browser para el escritorio y el móvil. "
           "Usa python -m pytest -q para la suite completa." if network else
           "Sin red usa swarm-check test para las pruebas locales. La vista de navegador y las pruebas "
           "que requieren sockets se omiten y deben indicarse como pendientes.")
        + " Informa de los archivos y comprobaciones reales. No reinicies la instancia que te ejecuta." + extra
    )
