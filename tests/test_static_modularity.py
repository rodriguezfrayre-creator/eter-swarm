"""Límites de tamaño de los módulos estáticos del frontend (Fase 3).

La regla de modularidad pide fuentes por debajo de 400 líneas. `app.js` es el
orquestador heredado que la Fase 3 empieza a descomponer (markdown, memoria y
cuaderno ya extraídos a módulos propios); queda fuera de este guard hasta que
se complete su división, pero todos los módulos nuevos sí se verifican aquí.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"
MAX_LINES = 400
# Orquestador heredado y módulos de fases previas: no se amplían en esta tarea.
LEGACY_ALLOWLIST = {
    "app.js", "index.html", "styles.css", "themes.css", "sections.css",
    "studio-plus.css", "studio-plus.js", "workbench.js", "odyssey.js",
}


def _line_count(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def test_static_js_modules_stay_under_limit():
    violations = []
    for path in sorted(STATIC.glob("*.js")):
        if path.name in LEGACY_ALLOWLIST:
            continue
        count = _line_count(path)
        if count > MAX_LINES:
            violations.append(f"{path.name}: {count} lines (max {MAX_LINES})")
    assert not violations, "Static JS modules exceeding MAX_LINES:\n" + "\n".join(violations)


def test_phase3_modules_exist_and_are_sized():
    for name in ("notebook.js", "markdown.js", "app-memory.js", "notebook.css", "design-tokens.css"):
        path = STATIC / name
        assert path.exists(), f"Falta el módulo de la Fase 3: {name}"
        count = _line_count(path)
        assert count <= MAX_LINES, f"{name}: {count} lines (max {MAX_LINES})"
