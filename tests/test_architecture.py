"""Architectural guardrails: line-count ceiling (<=500 L) and DAG layering (no circular server imports)."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_LINES = 500
ALLOWLIST: set[str] = set()

LAYERED_MODULES = [
    "server.py",
    "config.py",
    "models.py",
    "state.py",
    "slot_catalog.py",
    "slot_runtime.py",
    "arch_gate.py",
    "slot_runners.py",
    "runner_ollama.py",
    "runner_opencode.py",
    "runner_codex.py",
    "hub.py",
    "hub_dispatch.py",
    "hub_ops.py",
    "lifecycle.py",
]


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".", 1)[0])
    return names


def test_modular_files_stay_under_line_limit():
    targets = [ROOT / name for name in LAYERED_MODULES] + sorted((ROOT / "routers").glob("*.py"))
    violations = []
    for path in targets:
        rel = path.relative_to(ROOT).as_posix()
        if rel in ALLOWLIST:
            continue
        count = len(path.read_text(encoding="utf-8").splitlines())
        if count > MAX_LINES:
            violations.append(f"{rel}: {count} lines (max {MAX_LINES})")
    assert not violations, "Modules exceeding MAX_LINES:\n" + "\n".join(violations)


def test_routers_never_import_server():
    offenders = []
    for path in sorted((ROOT / "routers").glob("*.py")):
        if "server" in _imported_roots(path):
            offenders.append(path.relative_to(ROOT).as_posix())
    assert not offenders, f"Routers must not import server: {offenders}"


def test_core_layers_never_import_server_or_routers():
    offenders = []
    for name in LAYERED_MODULES:
        if name == "server.py":
            continue
        imported = _imported_roots(ROOT / name)
        if "server" in imported or "routers" in imported:
            offenders.append(f"{name}: {sorted(imported & {'server', 'routers'})}")
    assert not offenders, "Core modules must not import server or routers:\n" + "\n".join(offenders)
