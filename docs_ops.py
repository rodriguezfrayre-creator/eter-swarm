"""Project Docs & Shared Memory store (Markdown files on disk, 0 MB vector overhead)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

CONFIG_ROOT = Path.home() / ".config" / "eter-swarm"
GLOBAL_CONTEXT_FILE = CONFIG_ROOT / "CONTEXTO_ETER.md"
KNOWLEDGE_FILE = CONFIG_ROOT / "KNOWLEDGE.md"
PROJECTS_DOCS_DIR = CONFIG_ROOT / "projects"

PROJECT_DOC_NAMES = ("SPEC.md", "ARCHITECTURE.md", "DECISIONS.md")

DEFAULT_GLOBAL_CONTEXT = """# Contexto Maestro de Eter (`CONTEXTO_ETER.md`)

- **Sistema:** CachyOS (Arch Linux) · Kernel personalizado `7.3.6-3-cachyos-lto` (`EEVDF + Clang ThinLTO + AutoFDO + Propeller + scx_lavd`), con `7.3.5-2-cachyos-eac` reservado en Limine para Fortnite.
- **Hardware:** AMD Ryzen 5 4500 (6C/12T) · NVIDIA RTX 3050 8 GB (`nvidia-open`, LACT `135 W`) · 16 GB RAM + ZRAM `lz4` · Monitor `DP-2` `1920x1080@200Hz` (`vrr = 2`).
- **Escritorio `.eter`:** Hyprland (Wayland) + dos instancias Quickshell (`end4-pC` y `sekai-phone`), tipografía `JetBrainsMono Nerd Font`, sincronización de color `eter-theme`, vinilo ZZZ (`EterVinylDisc.qml`).
- **Reglas inviolables de entorno:**
  - Audio salida por cable = Realtek (`alsa_output.pci-0000_09_00.6.analog-stereo`); Logitech USB es **solo micrófono**.
  - Bluetooth `ControllerMode = dual` (Joy-Con 2 BLE `deskpuck` 7.5 ms + Redmi Buds 6 Play).
  - No modificar kernel, Limine, `/etc/sysctl.d/`, audio ni Waydroid salvo petición explícita.
- **Estética preferida:** **Sekai de Eter** (ciruela oscuro + acento rosa + compositores/ajustes en crema `#fff7f2` con tinta ciruela `#54244f`, tipografía `Sekai Sans` / `JetBrainsMono`) + carácter ZZZ/HSR sobrio. **Cero "AI slop"** (cero emojis como iconos UI, cero tarjetas SaaS genéricas idénticas, contraste WCAG AA).
"""

DEFAULT_PROJECT_DOCS = {
    "SPEC.md": "# Especificación del Proyecto\n\nDescribe aquí el objetivo, alcance, requisitos clave y criterios de aceptación.\n",
    "ARCHITECTURE.md": "# Arquitectura & Módulos\n\nMapa de archivos, flujo de datos, endpoints y restricciones técnicas.\n",
    "DECISIONS.md": "# Registro de Decisiones (ADR)\n\n- Decisiones aprobadas por el usuario y el Supervisor para mantener coherencia entre las 6 unidades.\n",
}


def ensure_global_context() -> Path:
    CONFIG_ROOT.mkdir(parents=True, exist_ok=True)
    if not GLOBAL_CONTEXT_FILE.exists():
        GLOBAL_CONTEXT_FILE.write_text(DEFAULT_GLOBAL_CONTEXT, encoding="utf-8")
    if not KNOWLEDGE_FILE.exists():
        KNOWLEDGE_FILE.write_text(
            "# Base de Conocimiento Actualizada de Fairy (`KNOWLEDGE.md`)\n\n"
            "> Memoria viva de `UNIT-06 · Fairy Local`. Se actualiza automáticamente cuando investiga en la web o con `/aprender <tema>`.\n",
            encoding="utf-8",
        )
    return GLOBAL_CONTEXT_FILE


def project_docs_dir(project_id: str) -> Path:
    d = PROJECTS_DOCS_DIR / project_id
    d.mkdir(parents=True, exist_ok=True)
    for name, template in DEFAULT_PROJECT_DOCS.items():
        p = d / name
        if not p.exists():
            p.write_text(template, encoding="utf-8")
    return d


def read_all_docs(project_id: str) -> dict[str, str]:
    ensure_global_context()
    pdir = project_docs_dir(project_id)
    out = {
        "CONTEXTO_ETER.md": GLOBAL_CONTEXT_FILE.read_text(encoding="utf-8"),
        "KNOWLEDGE.md": KNOWLEDGE_FILE.read_text(encoding="utf-8"),
    }
    for name in PROJECT_DOC_NAMES:
        out[name] = (pdir / name).read_text(encoding="utf-8")
    return out


def write_doc(project_id: str, doc_name: str, content: str) -> dict[str, Any]:
    ensure_global_context()
    if doc_name == "CONTEXTO_ETER.md":
        GLOBAL_CONTEXT_FILE.write_text(content, encoding="utf-8")
        return {"ok": True, "doc": doc_name, "bytes": len(content.encode("utf-8"))}
    if doc_name == "KNOWLEDGE.md":
        KNOWLEDGE_FILE.write_text(content, encoding="utf-8")
        return {"ok": True, "doc": doc_name, "bytes": len(content.encode("utf-8"))}
    if doc_name not in PROJECT_DOC_NAMES:
        raise ValueError(f"Documento no permitido: {doc_name}")
    pdir = project_docs_dir(project_id)
    (pdir / doc_name).write_text(content, encoding="utf-8")
    return {"ok": True, "doc": doc_name, "bytes": len(content.encode("utf-8"))}


def build_injected_context(project_id: str, project_name: str, max_chars: int = 3600) -> str:
    docs = read_all_docs(project_id)
    parts: list[str] = [f"[CONTEXTO COMPARTIDO · Proyecto: {project_name}]"]
    for key, limit in (
        ("CONTEXTO_ETER.md", 1200),
        ("SPEC.md", 1000),
        ("DECISIONS.md", 1000),
    ):
        txt = (docs.get(key) or "").strip()
        if txt:
            parts.append(f"### {key}\n{txt[:limit]}")
    joined = "\n\n".join(parts)
    return joined[:max_chars]
