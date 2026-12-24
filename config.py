"""Paths, defaults and persistent configuration helpers for .eter Swarm."""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

import db
import docs_ops
import git_ops

ANTIGRAVITY_MCP_CONFIG = Path.home() / ".gemini" / "config" / "mcp_config.json"

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
CONFIG_ROOT = Path.home() / ".config" / "eter-swarm"
PROFILES_DIR = CONFIG_ROOT / "profiles"
RUNS_DIR = CONFIG_ROOT / "runs"
UPLOADS_DIR = CONFIG_ROOT / "uploads"
LIBRARY_DIR = CONFIG_ROOT / "library"
CONFIG_FILE = CONFIG_ROOT / "config.json"
ETER_THEME_FILE = Path.home() / ".config" / "eter" / "theme.json"
GLOBAL_CODEX_MODELS = Path.home() / ".codex" / "models_cache.json"
CODEX_BIN = shutil.which("codex") or str(Path.home() / ".local" / "bin" / "codex")
NOTIFY_BIN = shutil.which("notify-send")
RECIPE_WORKER_LOCK = Path("/tmp/whatsapp-recetas-busy.lock")

VALID_EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra", "persistent")

DEFAULT_SLOTS = [
    {
        "id": 1,
        "code": "UNIT-01",
        "name": "Astra Prime",
        "role": "Arquitecto & Planificación",
        "specialty": "architecture",
        "provider": "codex",
        "accent": "#ff5d8f",
        "model": "",
        "effort": "high",
        "sandbox": "workspace-write",
        "reserved": False,
    },
    {
        "id": 2,
        "code": "UNIT-02",
        "name": "Hoshimi UI",
        "role": "Frontend & Dirección Visual",
        "specialty": "visual",
        "provider": "codex",
        "accent": "#f5c451",
        "model": "",
        "effort": "medium",
        "sandbox": "workspace-write",
        "reserved": True,
    },
    {
        "id": 3,
        "code": "UNIT-03",
        "name": "Silver Core",
        "role": "Backend & Sistemas",
        "specialty": "coding",
        "provider": "codex",
        "accent": "#6ecbff",
        "model": "",
        "effort": "medium",
        "sandbox": "workspace-write",
        "reserved": False,
    },
    {
        "id": 4,
        "code": "UNIT-04",
        "name": "Stelle QA",
        "role": "Auditoría, Tests & Seguridad",
        "specialty": "audit",
        "provider": "codex",
        "accent": "#b58bff",
        "model": "",
        "effort": "high",
        "sandbox": "read-only",
        "reserved": False,
    },
    {
        "id": 5,
        "code": "UNIT-05",
        "name": "Bangboo Ops",
        "role": "Docs, Git & Automatización",
        "specialty": "ops",
        "provider": "codex",
        "accent": "#4de3a6",
        "model": "",
        "effort": "low",
        "sandbox": "workspace-write",
        "reserved": False,
    },
    {
        "id": 6,
        "code": "UNIT-06",
        "name": "Fairy Local",
        "role": "Agente Local & Co-piloto $0 (RTX 3050)",
        "specialty": "local",
        "provider": "ollama",
        "accent": "#98f5c7",
        "model": "",
        "effort": "medium",
        "sandbox": "workspace-write",
        "reserved": False,
    },
    {
        "id": 7,
        "code": "UNIT-07",
        "name": "OpenCode Go",
        "role": "Multi-Modelo Cloud · OpenCode Go",
        "specialty": "coding",
        "provider": "opencode",
        "accent": "#38bdf8",
        "model": "opencode-go/deepseek-v4-pro",
        "effort": "medium",
        "sandbox": "workspace-write",
        "reserved": False,
    },
]

SPECIALTY_DEFAULTS = {1: "architecture", 2: "visual", 3: "coding", 4: "audit", 5: "ops", 6: "local", 7: "coding"}
HANDLE_DEFAULTS = {1: "astra", 2: "hoshimi", 3: "silver", 4: "stelle", 5: "blade", 6: "fairy", 7: "opencode"}
DEFAULT_BRANDING = {
    "app_name": ".eter Swarm",
    "app_subtitle": "5 Codex · Go · 1 Local",
    "user_name": "Eter",
    "supervisor_name": "Antigravity",
    "supervisor_handle": "antigravity",
}

IDLE_TIMEOUT = 30 * 60
MENTION_RE = re.compile(r"@([a-zA-Z0-9_-]+)")
ATTACHMENT_COOKIE = "swarm_attachment_session"


def _setting(name: str) -> Any:
    """Resolve module constant, honoring runtime monkeypatches on `server` without circular imports."""
    srv = sys.modules.get("server")
    if srv is not None and hasattr(srv, name):
        return getattr(srv, name)
    return globals()[name]


def is_recipe_worker_busy() -> bool:
    """Keep recipe units reserved while the lock's owner is alive."""
    lock: Path = _setting("RECIPE_WORKER_LOCK")
    try:
        pid = lock.read_text().strip()
        if pid.isascii() and pid.isdecimal() and Path(f"/proc/{pid}").exists():
            return True
        # Avoid removing a lock that another worker replaced while we checked.
        if lock.read_text().strip() == pid:
            lock.unlink(missing_ok=True)
    except OSError:
        pass
    return False


def ensure_dirs() -> None:
    config_root: Path = _setting("CONFIG_ROOT")
    profiles_dir: Path = _setting("PROFILES_DIR")
    runs_dir: Path = _setting("RUNS_DIR")
    uploads_dir: Path = _setting("UPLOADS_DIR")
    library_dir: Path = _setting("LIBRARY_DIR")
    app_dir: Path = _setting("APP_DIR")
    for d in (config_root, profiles_dir, runs_dir, uploads_dir, library_dir, git_ops.WORKTREES_DIR):
        d.mkdir(parents=True, exist_ok=True)
    for slot in DEFAULT_SLOTS:
        if slot["provider"] == "codex":
            (profiles_dir / f"slot-{slot['id']}").mkdir(parents=True, exist_ok=True)
    db.init_db(default_cwd=str(app_dir))
    docs_ops.ensure_global_context()


def load_config() -> dict[str, Any]:
    ensure_dirs()
    config_file: Path = _setting("CONFIG_FILE")
    app_dir: Path = _setting("APP_DIR")
    if config_file.exists():
        try:
            data = json.loads(config_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("slots"), list):
                changed = False
                existing_ids = {s.get("id") for s in data["slots"]}
                for s in data["slots"]:
                    if "specialty" not in s:
                        s["specialty"] = SPECIALTY_DEFAULTS.get(s.get("id"), "coding")
                        changed = True
                    if "provider" not in s:
                        s["provider"] = "ollama" if s.get("id") == 6 else "codex"
                        changed = True
                    if "reserved" not in s:
                        s["reserved"] = s.get("id") == 2
                        changed = True
                    if "handle" not in s or not str(s.get("handle") or "").strip():
                        s["handle"] = HANDLE_DEFAULTS.get(s.get("id"), f"unit{s.get('id')}")
                        changed = True
                if 7 not in existing_ids:
                    data["slots"].append({**DEFAULT_SLOTS[6], "handle": HANDLE_DEFAULTS[7]})
                    changed = True
                if "branding" not in data or not isinstance(data.get("branding"), dict):
                    data["branding"] = dict(DEFAULT_BRANDING)
                    changed = True
                else:
                    for bk, bv in DEFAULT_BRANDING.items():
                        if bk not in data["branding"]:
                            data["branding"][bk] = bv
                            changed = True
                if "quality_gates" not in data:
                    data["quality_gates"] = []
                    changed = True
                if "active_project_id" not in data:
                    data["active_project_id"] = db.DEFAULT_PROJECT_ID
                    changed = True
                if "custom_theme" not in data:
                    data["custom_theme"] = {}
                    changed = True
                if changed:
                    save_config(data)
                return data
        except (OSError, ValueError):
            pass
    cfg = {
        "theme": "sekai-eter",
        "custom_theme": {},
        "branding": dict(DEFAULT_BRANDING),
        "active_project_id": db.DEFAULT_PROJECT_ID,
        "default_cwd": str(app_dir),
        "quality_gates": [],
        "slots": [{**s, "handle": HANDLE_DEFAULTS.get(s["id"], f"unit{s['id']}")} for s in DEFAULT_SLOTS if s["id"] != 6],
    }
    save_config(cfg)
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    ensure_dirs()
    config_file: Path = _setting("CONFIG_FILE")
    tmp = config_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(config_file)


def profile_dir(slot_id: int) -> Path:
    profiles_dir: Path = _setting("PROFILES_DIR")
    d = profiles_dir / f"slot-{slot_id}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def read_eter_theme() -> dict[str, str]:
    theme_file: Path = _setting("ETER_THEME_FILE")
    if theme_file.exists():
        try:
            return json.loads(theme_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {"name": "evernight", "c1": "#c08cf2", "c2": "#8ea3ff", "c3": "#ff75ac", "border": "#c8b6ff"}
