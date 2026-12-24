"""Bounded, offline review of static HTML entry points."""
from __future__ import annotations

import asyncio
import contextvars
import mission_design

direction=contextvars.ContextVar("visual_direction",default=None)
import json
import os
import shutil
import signal
import tempfile
from pathlib import Path

import worker_tools

_MAX_PAGES = 4
_TIMEOUT = 30
_HTML = {".html", ".htm"}
_ASSETS = {".css", ".js", ".mjs", ".cjs"}
_ENTRY_POINTS = ("index.html", "static/index.html", "public/index.html",
                 "dist/index.html", "build/index.html")


def _safe_file(root: Path, name: str) -> Path | None:
    parts = name.split("/")
    if ("\\" in name or ":" in name or any(ord(char) < 32 or char == "\x7f" for char in name)
            or any(not part or part.startswith(".") for part in parts)):
        raise ValueError
    candidate = root
    for part in parts:
        candidate /= part
        if candidate.is_symlink():
            raise ValueError
    return candidate if candidate.is_file() else None


def _select_pages(root: Path, changed: list[str]) -> tuple[list[str], list[str]]:
    pages = []
    issues = []
    assets_changed = False
    for name in dict.fromkeys(changed):
        suffix = Path(name).suffix.lower()
        if suffix not in _HTML | _ASSETS:
            continue
        try:
            candidate = _safe_file(root, name)
        except ValueError:
            message = "Ruta visual bloqueada. Usa un archivo del proyecto sin enlaces simbólicos."
            if message not in issues:
                issues.append(message)
            continue
        if suffix in _ASSETS:
            assets_changed = True  # Un recurso eliminado también puede romper el index.
        elif candidate is not None:
            pages.append(name)

    if assets_changed:
        for name in _ENTRY_POINTS:
            try:
                if _safe_file(root, name) is None:
                    continue
            except ValueError:
                issues.append(f"{name} está bloqueado. Usa un index.html sin enlaces simbólicos.")
                continue
            if name not in pages:
                pages.insert(0, name)
            break
    if len(pages) > _MAX_PAGES:
        issues.append(f"Revisión parcial. Divide los cambios en grupos de hasta {_MAX_PAGES} páginas.")
    return pages[:_MAX_PAGES], issues


async def _run(root: Path, pages: list[str]) -> dict:
    kit = worker_tools.TOOL_HOME
    node = kit / "node_modules/.bin/node"
    executable = str(node) if node.is_file() else shutil.which("node", path=os.defpath)
    if executable is None:
        raise OSError("Node no disponible")
    script = worker_tools.STUDIO / "tools" / "visual_review.cjs"
    with tempfile.TemporaryDirectory(prefix="swarm-visual-") as scratch:
        env = worker_tools.environment(root, {
            "PATH": os.defpath, "HOME": scratch, "TMPDIR": scratch,
            "XDG_CONFIG_HOME": scratch, "XDG_CACHE_HOME": scratch,
            "LANG": "C.UTF-8",
        })
        env.pop("VIRTUAL_ENV", None)
        env["PATH"] = os.pathsep.join((str(kit / "bin"), str(kit / "node_modules/.bin"), os.defpath))
        process = await asyncio.create_subprocess_exec(
            executable, str(script), str(kit / "node_modules" / "playwright"),
            cwd=scratch, env=env, start_new_session=True,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            payload = json.dumps({"root": str(root), "pages": pages, "design":bool(direction.get())}).encode()
            stdout, _ = await asyncio.wait_for(process.communicate(payload), _TIMEOUT)
        finally:
            if process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await process.wait()
        if process.returncode:
            raise OSError("Fallo de Playwright")
        result = json.loads(stdout)
        if not isinstance(result, dict):
            raise TypeError
        if direction.get():
            proofs=result.pop("proofs",[])
            if len(proofs)!=2*len(pages): raise ValueError("Capturas incompletas")
            notes=[]
            for i,frame in enumerate(proofs):
                filename=Path(scratch)/f"frame-{i}.png"
                palette=await asyncio.to_thread(mission_design.palette,filename.read_bytes())
                if not palette: raise ValueError("Captura inválida")
                notes.append(mission_design.compare(frame,palette,direction.get()))
            result["visual"]=notes
        return result


async def review(root: Path, changed: list[str]) -> dict:
    """Review changed static pages, returning project-relative names and diagnostics."""
    root = root.resolve()
    if worker_tools.studio_project(str(root)):
        return {"ok": True, "issues": [], "checked": []}

    pages, issues = _select_pages(root, changed)
    metrics={}
    checked = []
    if pages:
        try:
            result = await _run(root, pages)
            if result.get("visual"): metrics["visual"]=result["visual"]
            findings = result.get("issues")
            audited = result.get("checked")
            if (not isinstance(findings, list) or not all(isinstance(i, str) for i in findings)
                    or not isinstance(audited, list) or any(name not in pages for name in audited)):
                raise ValueError
            issues.extend(findings)
            checked = [name for name in pages if name in audited]
            if not findings and len(checked) < len(pages):
                issues.append("Revisión incompleta. Comprueba que Chromium pueda cargar las páginas.")
        except TimeoutError:
            issues.append(f"La revisión visual excedió {_TIMEOUT} segundos. Revisa scripts que bloquean la carga.")
        except (OSError, TypeError, ValueError):
            issues.append("No se pudo ejecutar la revisión visual. Comprueba Node y Chromium con swarm-check doctor.")
    return {"ok": not issues, "issues": issues, "checked": checked,**metrics}
