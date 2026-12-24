"""Two-level modularity rule injection and automated architecture quality gates (Layer 2)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import worker_tools

MAX_LINES = 500
MAX_AGENTS_MD_CHARS = 8000
ARCH_GUARD_ENV = "ETER_ARCH_GATE_ACTIVE"

GLOBAL_MODULARITY_MARKER = "Regla de modularidad:"
GLOBAL_MODULARITY_RULE = (
    "Regla de modularidad: Separa cada módulo por responsabilidad real (UI, estado, lógica de negocio, "
    "rutas/servicios, configuración) con tope duro de 500 líneas por archivo de código fuente "
    "(zona sana: 100–400 líneas; si un archivo cohesivo mide 400–499 líneas, no lo partas sin una "
    "sub-responsabilidad real). Prohibida la fragmentación artificial: no crees micro-parches CSS/JS "
    "de 10–30 líneas, recortes parte1/parte2 del mismo flujo ni wrappers sin aislamiento real; un "
    "archivo corto (40–90 líneas) solo es válido si cubre una responsabilidad completa (router, estado, "
    "WebSocket o fachada)."
)

CODE_EXTENSIONS = frozenset({
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".css", ".html", ".rs", ".qml", ".go",
})
IGNORED_PARTS = frozenset({
    "node_modules", "dist", "build", ".venv", "venv", "tests", "__pycache__", ".git",
})
IGNORED_FILES = frozenset({
    "package-lock.json", "uv.lock", "Cargo.lock", "pnpm-lock.yaml", "yarn.lock", "poetry.lock",
})


def read_workspace_agents_md(cwd: str | Path | None, max_chars: int = MAX_AGENTS_MD_CHARS) -> str:
    """Read `<cwd>/AGENTS.md` if present (fail-open, never falls back to eter-swarm's own AGENTS.md)."""
    if not cwd:
        return ""
    try:
        path = Path(cwd).expanduser() / "AGENTS.md"
        if not path.is_file():
            return ""
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        if not text:
            return ""
        if len(text) > max_chars:
            text = text[:max_chars].rstrip() + "\n[... AGENTS.md truncado por tamaño ...]"
        return text
    except OSError:
        return ""


def build_modularity_block(cwd: str | Path | None = None) -> str:
    """Build Level 1 (universal) + optional Level 2 (workspace AGENTS.md) guidance block."""
    block = GLOBAL_MODULARITY_RULE
    local_agents = read_workspace_agents_md(cwd)
    if local_agents:
        block += f"\n\n[AGENTS.md del proyecto]\n{local_agents}"
    return block


def inject_modularity_rules(text: str, cwd: str | Path | None = None) -> str:
    """Append modularity rules idempotently (never duplicates within the same turn)."""
    base = text or ""
    if GLOBAL_MODULARITY_MARKER in base:
        return base
    block = build_modularity_block(cwd)
    return f"{base}\n\n{block}" if base else block


def _is_checked_code_file(rel: Path) -> bool:
    if rel.suffix.lower() not in CODE_EXTENSIONS:
        return False
    name = rel.name.lower()
    if name in IGNORED_FILES or name.endswith((".min.js", ".min.css", ".bundle.js")):
        return False
    return not any(part in IGNORED_PARTS for part in rel.parts[:-1])


def _count_lines(path: Path) -> int:
    try:
        return len(path.read_text(encoding="utf-8", errors="replace").splitlines())
    except OSError:
        return 0


def _git_run(cwd: Path, args: list[str]) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _head_line_count(cwd: Path, rel_posix: str) -> int | None:
    res = _git_run(cwd, ["show", f"HEAD:{rel_posix}"])
    if res is None or res.returncode != 0:
        return None
    return len(res.stdout.splitlines())


def check_generic_modularity(cwd: Path, max_lines: int = MAX_LINES) -> dict[str, Any] | None:
    """Check created/modified code files against max_lines without blocking unchanged legacy files.

    Returns a failed quality-gate dict on violations, or None when clean / non-Git workspace.
    """
    t0 = time.time()
    inside = _git_run(cwd, ["rev-parse", "--is-inside-work-tree"])
    if inside is None or inside.returncode != 0 or inside.stdout.strip() != "true":
        return None

    has_head = (_git_run(cwd, ["rev-parse", "--verify", "HEAD"]) or subprocess.CompletedProcess([], 1)).returncode == 0
    status = _git_run(cwd, ["status", "--porcelain", "-uall"])
    if status is None or status.returncode != 0:
        return None

    violations: list[str] = []
    for raw in status.stdout.splitlines():
        if len(raw) < 4:
            continue
        code = raw[:2]
        if "D" in code:
            continue
        entry = raw[3:].strip()
        if " -> " in entry:
            entry = entry.split(" -> ", 1)[1].strip()
        entry = entry.strip('"')
        rel = Path(entry)
        if not _is_checked_code_file(rel):
            continue
        full = cwd / rel
        if not full.is_file():
            continue
        cur = _count_lines(full)
        if cur <= max_lines:
            continue
        prev = _head_line_count(cwd, rel.as_posix()) if has_head else None
        if prev is None:
            violations.append(f"{rel.as_posix()}: {cur} líneas (archivo nuevo supera el límite de {max_lines})")
        elif cur > prev:
            violations.append(
                f"{rel.as_posix()}: {cur} líneas (creció de {prev} → {cur} por encima del límite de {max_lines})"
            )

    if not violations:
        return None

    summary = (
        f"Límite de modularidad ({max_lines} líneas) excedido en archivos creados/modificados:\n"
        + "\n".join(f"- {v}" for v in violations)
        + "\nExtrae un módulo nuevo antes de reintentar."
    )
    return {
        "command": "arch-gate:modularity",
        "ok": False,
        "exit_code": 1,
        "duration_s": round(time.time() - t0, 2),
        "output": summary[-1500:],
    }


def run_architecture_gates(cwd: Path, max_lines: int = MAX_LINES) -> list[dict[str, Any]]:
    """Run repo-specific tests/test_architecture.py (if present) plus generic multi-language modularity gate."""
    results: list[dict[str, Any]] = []
    arch_test = cwd / "tests" / "test_architecture.py"
    if arch_test.is_file() and os.environ.get(ARCH_GUARD_ENV) != "1":
        t0 = time.time()
        cmd_list = [sys.executable, "-m", "pytest", "tests/test_architecture.py", "-q"]
        env = {**worker_tools.environment(cwd), ARCH_GUARD_ENV: "1"}
        try:
            res = subprocess.run(
                cmd_list,
                cwd=str(cwd),
                env=env,
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            results.append(
                {
                    "command": "pytest tests/test_architecture.py -q",
                    "ok": res.returncode == 0,
                    "exit_code": res.returncode,
                    "duration_s": round(time.time() - t0, 2),
                    "output": ((res.stdout or "") + "\n" + (res.stderr or "")).strip()[-1500:],
                }
            )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            results.append(
                {
                    "command": "pytest tests/test_architecture.py -q",
                    "ok": False,
                    "exit_code": -1,
                    "duration_s": round(time.time() - t0, 2),
                    "output": str(exc),
                }
            )

    generic_failure = check_generic_modularity(cwd, max_lines=max_lines)
    if generic_failure is not None:
        results.append(generic_failure)
    return results
