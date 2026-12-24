#!/usr/bin/env python3
""".eter Swarm — Studio, hierarchical approval controller and local project services."""
from __future__ import annotations

import asyncio
import base64
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from functools import lru_cache, wraps
from inspect import signature
from io import StringIO
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote, unquote

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import attachments
import chat_access
import chat_media
import chat_recovery
import cognitive_ops
import db
import docs_ops
import fairy_control
import fairy_expression
import fairy_rounds
import git_ops
import hierarchy
import hierarchy_provider
import minion_routines
import agent_registry
import remote_service
import mobile_approval
import odyssey_api
import odyssey_store
import ollama_ops
import opencode_ops
import pdf_ops
import preview_ops
import studio_references
import studio_skills
import swarm_browser
import web_ops
import worker_tools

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


def is_recipe_worker_busy() -> bool:
    """Keep recipe units reserved while the lock's owner is alive."""
    try:
        pid = RECIPE_WORKER_LOCK.read_text().strip()
        if pid.isascii() and pid.isdecimal() and Path(f"/proc/{pid}").exists():
            return True
        # Avoid removing a lock that another worker replaced while we checked.
        if RECIPE_WORKER_LOCK.read_text().strip() == pid:
            RECIPE_WORKER_LOCK.unlink(missing_ok=True)
    except OSError:
        pass
    return False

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
_QUOTA_CACHE: dict[int, tuple[float, dict[str, Any]]] = {}
# Only dashboard refreshes can reuse a directory scan. Routing always checks disk.
_QUOTA_SCANS: dict[int, tuple[Path, float]] = {}


def unit_access(slot: dict[str, Any]) -> dict[str, Any]:
    """Worker capabilities as enforced by hierarchy_provider.slot_turn.

    Write and network are only granted when the approved mission requests them.
    """
    provider = slot.get("provider")
    write = slot.get("sandbox") == "workspace-write"
    if provider == "codex":
        # Codex workers keep their shell; network requires a writable sandbox.
        return {"write": write, "network": write, "terminal": True, "per_mission": True}
    if provider == "opencode":
        # The bubblewrap terminal exists only for writable workers; network is its flag.
        terminal = write and hierarchy_provider.oc_terminal_available()
        return {"write": write, "network": terminal, "terminal": terminal, "per_mission": True}
    # Fairy Local uses its own read-only / safe-test tools, not a project terminal.
    return {"write": False, "network": None, "terminal": False, "per_mission": False}


def _apply_quota_resets(raw_result: dict[str, Any], now: float | None = None) -> dict[str, Any]:
    """Apply elapsed reset windows without changing the cached session reading."""
    result = raw_result.copy()
    if not result.get("available"):
        return result
    if now is None:
        now = time.time()
    for window in ("primary", "secondary"):
        resets_at = result.get(f"{window}_resets_at")
        if resets_at is not None and now >= resets_at:
            result[f"{window}_used"] = 0.0
            result[f"{window}_free"] = 100.0
    if result["primary_free"] == 100.0:
        result.pop("primary_reset_pending", None)
    p_free = result["primary_free"]
    s_free = result["secondary_free"]
    result["label"] = f"5h: {round(p_free)}% · 7d: {round(s_free)}%"
    return result


def _recent_quota_lines(path: Path):
    """Read JSONL backwards in blocks, stopping at the latest usable quota."""
    with path.open("rb") as stream:
        pos = stream.seek(0, os.SEEK_END)
        partial = b""
        while pos:
            size = min(pos, 65536)
            pos -= size
            stream.seek(pos)
            lines = (stream.read(size) + partial).split(b"\n")
            partial = lines[0]
            for line in reversed(lines[1:]):
                if b'"rate_limits"' in line:
                    yield line
        if b'"rate_limits"' in partial:
            yield partial


def read_slot_quota(
    slot_cfg: dict[str, Any], opencode_budget_usd: float = 60.0, *,
    dashboard: bool = False, opencode_usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read real 5h/7d rate-limit quota remaining from Codex sessions or OpenCode Go DB (0 tokens, cached)."""
    if slot_cfg.get("provider") == "ollama":
        return {"available": True, "unlimited": True, "primary_free": 100.0, "secondary_free": 100.0, "label": "∞ Local ($0)"}
    if slot_cfg.get("provider") == "opencode":
        usage = opencode_usage
        if usage is None:
            usage = opencode_ops.read_opencode_go_usage(monthly_budget_usd=opencode_budget_usd)
        tot = usage["totals"]
        p_free = float(tot["free_5h_pct"])
        s_free = float(tot["free_7d_pct"])
        return {
            "available": bool(usage.get("readable", usage.get("db_found", False))),
            "unlimited": False,
            "plan": "opencode-go",
            "primary_free": p_free,
            "secondary_free": s_free,
            "monthly_free": float(tot["free_30d_pct"]),
            "cost_30d": tot["cost_30d"],
            "label": f"Go · 5h: {round(p_free)}% · 7d: {round(s_free)}%",
        }

    sid = int(slot_cfg["id"])
    pdir = profile_dir(sid)
    verified = fairy_control.live_quota(pdir)
    if verified:
        return _apply_quota_resets(verified)
    cached = _QUOTA_CACHE.get(sid)
    scan = _QUOTA_SCANS.get(sid)
    now = time.monotonic()
    if dashboard and cached and scan and scan[0] == pdir and now - scan[1] < 2:
        return _apply_quota_resets(cached[1])
    if scan and scan[0] != pdir:
        cached = None
    _QUOTA_SCANS[sid] = (pdir, now)
    sessions = []
    for path in pdir.glob("sessions/**/*.jsonl"):
        try:
            sessions.append((path.stat().st_mtime, path))
        except OSError:  # A session may rotate between directory listing and stat.
            continue
    if not sessions:
        empty = {"available": False, "unlimited": False, "label": "Sin lecturas aún"}
        _QUOTA_CACHE[sid] = (-1.0, empty)
        return empty.copy()
    sessions.sort(reverse=True)
    mtime = sessions[0][0]

    if cached and cached[0] == mtime:
        return _apply_quota_resets(cached[1])

    result: dict[str, Any] = {"available": False, "unlimited": False, "label": "Sin lecturas aún"}
    for _, jf in sessions[:3]:
        try:
            for line in _recent_quota_lines(jf):
                try:
                    obj = json.loads(line)
                except ValueError:  # Ignore the writer's unfinished last record.
                    continue
                if not isinstance(obj, dict):
                    continue
                payload = obj.get("payload")
                rl = (payload.get("rate_limits") if isinstance(payload, dict) else None) or obj.get("rate_limits")
                if not rl:
                    continue
                p_used = (rl.get("primary") or {}).get("used_percent")
                s_used = (rl.get("secondary") or {}).get("used_percent")
                p_reset = (rl.get("primary") or {}).get("resets_at")
                s_reset = (rl.get("secondary") or {}).get("resets_at")
                if p_used is not None:
                    p_free = max(0.0, round(100.0 - float(p_used), 1))
                    s_free = max(0.0, round(100.0 - float(s_used or 0.0), 1))
                    result = {
                        "available": True,
                        "unlimited": False,
                        "primary_used": round(float(p_used), 1),
                        "primary_free": p_free,
                        "secondary_used": round(float(s_used or 0.0), 1),
                        "secondary_free": s_free,
                        "primary_resets_at": float(p_reset) if p_reset is not None else None,
                        "secondary_resets_at": float(s_reset) if s_reset is not None else None,
                        "label": f"5h: {round(p_free)}% · 7d: {round(s_free)}%",
                    }
                    break
            if result.get("available"):
                break
        except (OSError, ValueError, AttributeError, TypeError, OverflowError):
            continue
    _QUOTA_CACHE[sid] = (mtime, result)
    return _apply_quota_resets(result)


def ensure_dirs() -> None:
    for d in (CONFIG_ROOT, PROFILES_DIR, RUNS_DIR, UPLOADS_DIR, LIBRARY_DIR, git_ops.WORKTREES_DIR):
        d.mkdir(parents=True, exist_ok=True)
    for slot in DEFAULT_SLOTS:
        if slot["provider"] == "codex":
            (PROFILES_DIR / f"slot-{slot['id']}").mkdir(parents=True, exist_ok=True)
    db.init_db(default_cwd=str(APP_DIR))
    docs_ops.ensure_global_context()


def load_config() -> dict[str, Any]:
    ensure_dirs()
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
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
                        s["reserved"] = (s.get("id") == 2)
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
        "default_cwd": str(APP_DIR),
        "quality_gates": [],
        "slots": [{**s, "handle": HANDLE_DEFAULTS.get(s["id"], f"unit{s['id']}")} for s in DEFAULT_SLOTS if s["id"] != 6],
    }
    save_config(cfg)
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    ensure_dirs()
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CONFIG_FILE)


def profile_dir(slot_id: int) -> Path:
    d = PROFILES_DIR / f"slot-{slot_id}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def codex_command(
    config: dict[str, Any], project_id: str, cwd: Path, sandbox: str, output: Path,
    model: str, effort: str, images: list[str], resume_tid: str | None, is_ollama: bool,
) -> list[str]:
    # -C and -s belong to exec, including when it has a resume subcommand.
    cmd = [CODEX_BIN, "exec", "-C", str(cwd), "-s", sandbox]
    if resume_tid:
        cmd.append("resume")
    cmd.extend(["--json", "--skip-git-repo-check", "-o", str(output)])
    # Only opt in for the configured project AND its exact canonical workspace.
    # A different dispatch directory must not inherit access from the active project.
    allowed = config.get("codex_network_projects")
    if (sandbox == "workspace-write" and not is_ollama and isinstance(allowed, dict)
            and allowed.get(project_id) == str(cwd.resolve())):
        cmd.extend(["-c", "sandbox_workspace_write.network_access=true"])
    if is_ollama and not resume_tid:
        cmd.extend(["--oss", "--local-provider", "ollama"])
    if model:
        cmd.extend(["-m", model])
    if not is_ollama and effort in VALID_EFFORTS:
        cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
    for img in images:
        cmd.extend(["-i", img])
    if resume_tid:
        cmd.append(resume_tid)
    cmd.append("-")
    return cmd


def send_desktop_notify(title: str, body: str, urgency: str = "normal") -> None:
    if not NOTIFY_BIN:
        return
    try:
        subprocess.Popen(
            [NOTIFY_BIN, "-a", ".eter Swarm", "-u", urgency, "-t", "4200", title, body[:180]],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


@lru_cache(maxsize=16)
def _codex_model_entries(path: Path, mtime_ns: int, size: int) -> list:
    """Cache only model metadata files. New contents invalidate the entry."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("models", []) if isinstance(data, dict) else data


def read_slot_models(slot_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    if slot_cfg.get("provider") == "ollama":
        models = ollama_ops.cached_ollama_models()
        return models or [
            {
                "slug": "fairy-eter:latest",
                "display_name": "fairy-eter:latest (Ollama)",
                "description": "Modelo local en RTX 3050",
                "context_window": 32768,
                "default_effort": "medium",
                "efforts": ["low", "medium", "high"],
            }
        ]
    if slot_cfg.get("provider") == "opencode":
        models = opencode_ops.cached_opencode_models()
        return models or [
            {
                "slug": "opencode-go/deepseek-v4-pro",
                "display_name": "Deepseek V4 Pro (Go)",
                "description": "Suscripción OpenCode Go",
                "context_window": 200000,
                "default_effort": "medium",
                "efforts": ["low", "medium", "high"],
            }
        ]
    slot_id = int(slot_cfg["id"])
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    slot_cache = profile_dir(slot_id) / "models_cache.json"
    paths = (slot_cache,) if slot_cache.exists() else (GLOBAL_CODEX_MODELS,)
    for path in paths:
        if not path.exists():
            continue
        try:
            stat = path.stat()
            for m in _codex_model_entries(path, stat.st_mtime_ns, stat.st_size):
                if not isinstance(m, dict) or m.get("visibility") == "hide":
                    continue
                slug = m.get("slug") or m.get("id")
                if not slug or slug in merged:
                    continue
                efforts = [
                    e.get("effort") if isinstance(e, dict) else str(e)
                    for e in (m.get("supported_reasoning_levels") or [])
                ]
                merged[slug] = {
                    "slug": slug,
                    "display_name": m.get("display_name") or slug,
                    "description": (m.get("description") or "").strip(),
                    "context_window": m.get("context_window") or 0,
                    "default_effort": m.get("default_reasoning_level") or "medium",
                    **({"input_modalities":m["input_modalities"]} if m.get("input_modalities") else {}),
                    "efforts": efforts or ["low", "medium", "high"],
                }
                order.append(slug)
        except (OSError, ValueError):
            continue
    if order:
        return [merged[s] for s in order]
    return [
        {
            "slug": "gpt-6.1-sol",
            "display_name": "GPT-6.1-Sol",
            "description": "Balanced coding model",
            "context_window": 500000,
            "default_effort": "medium",
            "efforts": ["low", "medium", "high", "xhigh", "max", "ultra"],
        }
    ]


def supervisor_recommend(
    slot_cfg: dict[str, Any],
    available_models: list[dict[str, Any]],
    task_kind: str | None = None,
    prompt_hint: str = "",
    has_images: bool = False,
) -> dict[str, Any]:
    """
    Phase 1 upgraded Supervisor routing policy:
    - Local Ollama slots always use local models ($0).
    - Reserved slots (e.g. UNIT-02 in descanso laboral) stay on lightweight models.
    - Architecture & Audit slots NEVER downgrade to 'visual' on incidental keywords;
      only actual image attachments (-i) or explicit visual-only tasks pick Terra.
    """
    if slot_cfg.get("provider") == "ollama":
        m = available_models[0]
        return {
            "model": m["slug"],
            "display_name": m["display_name"],
            "effort": "medium",
            "context_window": m["context_window"],
            "reason": "Ejecución local en RTX 3050 vía Ollama · Cuota infinita ($0).",
            "kind": "local",
        }
    if slot_cfg.get("provider") == "opencode":
        by_slug_oc = {m["slug"]: m for m in available_models}
        chosen_oc = by_slug_oc.get("opencode-go/deepseek-v4-pro") or available_models[0]
        return {
            "model": chosen_oc["slug"],
            "display_name": chosen_oc["display_name"],
            "effort": "medium",
            "context_window": chosen_oc["context_window"],
            "reason": "Suscripción OpenCode Go · Cuota independiente de tus cuentas Codex.",
            "kind": "opencode",
        }

    slugs = [m["slug"] for m in available_models]
    by_slug = {m["slug"]: m for m in available_models}
    low_prompt = (prompt_hint or "").lower()
    specialty = (task_kind or slot_cfg.get("specialty") or "coding").lower()

    is_deep = any(
        k in low_prompt
        for k in ("arquitectura", "audita", "auditor", "refactor", "seguridad", "plan", "debug", "migración", "propuesta")
    )
    is_quick = any(
        k in low_prompt
        for k in ("prueba rápida", "resumen", "readme", "rápido", "breve", "commit", "typo", "sin_memoria")
    )

    # Respect strict role precedence for Architect and QA slots
    if specialty in ("architecture", "audit"):
        if has_images:
            effective_kind = "visual"
        elif is_quick and not is_deep:
            effective_kind = "ops"
        else:
            effective_kind = specialty
    elif has_images or specialty == "visual":
        effective_kind = "visual"
    elif is_quick and not is_deep:
        effective_kind = "ops"
    elif is_deep:
        effective_kind = "architecture"
    else:
        effective_kind = specialty

    ladders = {
        "architecture": ["gpt-6.3-astra", "gpt-6.2-astra", "gpt-6-astra", "gpt-6.2-sol", "gpt-6.1-sol"],
        "audit": ["gpt-6.3-astra", "gpt-6.2-astra", "gpt-6-astra", "gpt-6.2-sol", "gpt-6.1-sol"],
        "visual": ["gpt-6.1-terra", "gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-sol"],
        "coding": ["gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.3-astra", "gpt-6-astra", "gpt-6-sol"],
        "ops": ["gpt-6-luna", "gpt-6.2-sol", "gpt-6.1-sol", "gpt-5.6-luna"],
    }
    effort_map = {"architecture": "high", "audit": "high", "visual": "medium", "coding": "medium", "ops": "low"}
    reason_map = {
        "architecture": "Especialidad Arquitecto preservada (familia Astra + esfuerzo Alto).",
        "audit": "Especialidad Auditor QA preservada (familia Astra + esfuerzo Alto).",
        "visual": "Comprensión visual/UI y contexto de 500k (familia Terra + esfuerzo Medio).",
        "coding": "Velocidad y precisión en código con 500k de contexto (familia Sol + esfuerzo Medio).",
        "ops": "Eficiencia de cuota para tareas rápidas, docs y Git (familia Luna + esfuerzo Bajo).",
    }

    if slot_cfg.get("reserved"):
        preferred = ["gpt-6-luna", "gpt-6.1-terra", "gpt-6.1-sol"]
        chosen_slug = next((s for s in preferred if s in by_slug), slugs[0])
        chosen_effort = "low"
        reason = "Unidad en descanso laboral / baja cuota: modelo ligero + esfuerzo Bajo."
    else:
        ladder = ladders.get(effective_kind, ladders["coding"])
        chosen_slug = next((s for s in ladder if s in by_slug), slugs[0])
        chosen_effort = effort_map.get(effective_kind, "medium")
        if (is_deep and effective_kind in ("architecture", "audit") and "xhigh" in by_slug[chosen_slug]["efforts"]
                and any(k in low_prompt for k in ("crítico", "integral", "exhaustivo"))):
            chosen_effort = "xhigh"
        reason = reason_map.get(effective_kind, reason_map["coding"])

    model_info = by_slug[chosen_slug]
    if chosen_effort not in model_info["efforts"]:
        chosen_effort = model_info["default_effort"]

    return {
        "model": chosen_slug,
        "display_name": model_info["display_name"],
        "effort": chosen_effort,
        "context_window": model_info["context_window"],
        "reason": reason,
        "kind": effective_kind,
    }


def is_quota_error(text: str) -> bool:
    low = (text or "").lower()
    return any(
        tok in low
        for tok in (
            "rate_limit",
            "rate limit",
            "insufficient_quota",
            "quota exceeded",
            "usage limit",
            "too many requests",
            "status\":429",
            "http 429",
        )
    )


def parse_qa_verdict(text: str) -> str:
    """Parse structured QA verdict: APPROVED, CHANGES_REQUESTED, or UNKNOWN."""
    up = (text or "").upper()
    if re.search(r"\b(CAMBIOS REQUERIDOS|CHANGES REQUESTED|RECHAZADO|NO APROBADO|FAIL)\b", up):
        return "CHANGES_REQUESTED"
    if re.search(r"\b(APROBADO|APPROVED|PASS)\b", up):
        return "APPROVED"
    return "UNKNOWN"


def run_quality_gates(cwd: Path, commands: list[str]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for raw_cmd in commands:
        cmd = (raw_cmd or "").strip()
        if not cmd:
            continue
        t0 = time.time()
        try:
            res = subprocess.run(
                ["bash", "-c", cmd], check=False,
                cwd=str(cwd),
                env=worker_tools.environment(cwd),
                capture_output=True,
                text=True,
                timeout=90,
            )
            results.append(
                {
                    "command": cmd,
                    "ok": res.returncode == 0,
                    "exit_code": res.returncode,
                    "duration_s": round(time.time() - t0, 2),
                    "output": ((res.stdout or "") + "\n" + (res.stderr or "")).strip()[-1500:],
                }
            )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            results.append(
                {
                    "command": cmd,
                    "ok": False,
                    "exit_code": -1,
                    "duration_s": round(time.time() - t0, 2),
                    "output": str(exc),
                }
            )
    return results


def check_slot_auth(slot_cfg: dict[str, Any]) -> dict[str, Any]:
    if slot_cfg.get("provider") == "ollama":
        return ollama_ops.ollama_status()
    if slot_cfg.get("provider") == "opencode":
        return opencode_ops.opencode_status()
    slot_id = int(slot_cfg["id"])
    pdir = profile_dir(slot_id)
    env = os.environ.copy()
    env["CODEX_HOME"] = str(pdir)
    if not Path(CODEX_BIN).exists():
        return {"logged_in": False, "detail": "codex CLI no encontrado"}
    try:
        res = subprocess.run([CODEX_BIN, "login", "status"], check=False, env=env, capture_output=True, text=True, timeout=4)
        out = (res.stdout + " " + res.stderr).strip()
        low = out.lower()
        logged_in = res.returncode == 0 and ("logged in" in low or "authenticated" in low)
        return {"logged_in": logged_in, "detail": out or ("Conectada" if logged_in else "Sin sesión")}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"logged_in": False, "detail": str(exc)}


@dataclass
class SlotRuntime:
    slot_id: int
    status: str = "idle"
    run_id: str | None = None
    mission_id: str | None = None
    kanban_id: str | None = None
    thread_id: str | None = None
    project_id: str | None = None
    thread_invalidated: bool = False
    chat_thread_id: str | None = None
    prompt: str = ""
    cwd: str = ""
    active_model: str = ""
    active_effort: str = ""
    routing_reason: str = ""
    usage: dict[str, int] = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0})
    worktree_path: str | None = None
    worktree_branch: str | None = None
    base_sha: str | None = None
    repo_root: str | None = None
    quality_gates: list[dict[str, Any]] = field(default_factory=list)
    cooldown_until: float = 0.0
    failover_to: int | None = None
    started_at: float | None = None
    finished_at: float | None = None
    exit_code: int | None = None
    last_message: str = ""
    web_sources: list[dict[str, str]] = field(default_factory=list)
    learned_entry_id: str = ""
    cognitive_mode: str = ""
    events: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=120))
    _stream_prefix: StringIO = field(default_factory=StringIO, repr=False)
    process: asyncio.subprocess.Process | None = None
    task: asyncio.Task | None = field(default=None, repr=False)
    last_activity: float = field(default_factory=time.monotonic)
    done_event: asyncio.Event | None = None
    auth: dict[str, Any] = field(default_factory=lambda: {"logged_in": False, "detail": "Verificando..."})

    def record_event(self, event: dict[str, Any]) -> None:
        self.last_activity = time.monotonic()
        # Keep the active answer recoverable across snapshots even after log rotation.
        if len(self.events) == self.events.maxlen and self.status == "running":
            oldest = self.events[0]
            if oldest.get("kind") == "assistant":
                self._stream_prefix.write(oldest.get("text") or "")
        text = event.get("text") or ""
        if event.get("kind") != "assistant" and len(text) > 4096:
            event["text"] = text[:3072] + " … " + text[-1021:]
        self.events.append(event)

    def in_cooldown(self) -> bool:
        return self.cooldown_until > time.time()

    def to_public(self) -> dict[str, Any]:
        return {
            "slot_id": self.slot_id,
            "status": self.status,
            "run_id": self.run_id,
            "mission_id": self.mission_id,
            "kanban_id": self.kanban_id,
            "thread_id": self.thread_id,
            "project_id": self.project_id,
            "prompt": self.prompt,
            "cwd": self.cwd,
            "active_model": self.active_model,
            "active_effort": self.active_effort,
            "routing_reason": self.routing_reason,
            "usage": self.usage,
            "worktree_path": self.worktree_path,
            "worktree_branch": self.worktree_branch,
            "base_sha": self.base_sha,
            "repo_root": self.repo_root,
            "quality_gates": self.quality_gates,
            "cooldown_remaining_s": max(0, int(self.cooldown_until - time.time())),
            "failover_to": self.failover_to,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "exit_code": self.exit_code,
            "last_message": self.last_message,
            "web_sources": self.web_sources,
            "learned_entry_id": self.learned_entry_id,
            "cognitive_mode": self.cognitive_mode,
            "events": list(self.events) if self.status == "running" else [
                {**event, "text": event["text"][:4095] + "…"}
                if len(event.get("text") or "") > 4096 else event for event in self.events
            ],
            "stream_prefix": self._stream_prefix.getvalue() if self.status == "running" else "",
            "auth": self.auth,
        }


# Silence, not elapsed run time, determines when the watchdog fires.
IDLE_TIMEOUT = 30 * 60


async def _terminate_process(proc) -> None:
    if proc is None or getattr(proc, "returncode", None) is not None:
        return
    try:
        proc.terminate()
        await asyncio.wait_for(proc.wait(), timeout=3)
    except TimeoutError:
        proc.kill()
        await asyncio.wait_for(proc.wait(), timeout=3)
    except ProcessLookupError:
        pass


def _managed_run(fn):
    parameters = signature(fn)

    @wraps(fn)
    async def run(self, rt, scfg, *args, **kwargs):
        bound = parameters.bind(self, rt, scfg, *args, **kwargs)
        project_id = bound.arguments.get("project_id") or rt.project_id or db.DEFAULT_PROJECT_ID
        task = asyncio.current_task()
        loop = asyncio.get_running_loop()
        rt.last_activity = time.monotonic()

        def watch():
            nonlocal timer
            left = IDLE_TIMEOUT - (time.monotonic() - rt.last_activity)
            if left > 0:
                timer = loop.call_later(left, watch)
            elif not task.done():
                rt.record_event({"ts": time.time(), "kind": "stderr",
                                 "text": "Unidad sin actividad. Revisa el resultado parcial antes de reintentar."})
                task.cancel()

        timer = loop.call_later(IDLE_TIMEOUT, watch)
        try:
            await fn(self, rt, scfg, *args, **kwargs)
        except asyncio.CancelledError:
            rt.status = "stopped"
            rt.exit_code = -1
            raise
        except Exception as exc:  # noqa: BLE001 - finalize failed runs even for unexpected provider errors
            rt.status, rt.exit_code = "error", 1
            rt.record_event({"ts": time.time(), "kind": "stderr", "text": f"Error de preparación: {exc}"})
        finally:
            timer.cancel()
            try:
                await _terminate_process(rt.process)
            except (OSError, TimeoutError):
                rt.status, rt.exit_code = "error", 1
                rt.record_event({"ts": time.time(), "kind": "stderr", "text": "No se pudo confirmar la parada del proceso."})
            await _finish_run(self, rt, scfg, project_id)

    return run


async def _finish_run(hub, rt, scfg, project_id):
    # Retain a process that did not acknowledge termination. Dispatch must stay blocked.
    if rt.process is not None and rt.process.returncode is not None:
        rt.process = None
    rt.finished_at = time.time()
    rt.task = None
    if rt.status == "error" and rt.exit_code is None:
        rt.exit_code = 1
    if not rt.last_message and rt.status != "done":
        rt.last_message = rt._stream_prefix.getvalue() + "".join(
            e.get("text") or "" for e in rt.events if e.get("kind") == "assistant")
    rt._stream_prefix = StringIO()
    try:
        try:
            db.save_run(
                {
                    "run_id": rt.run_id,
                    "project_id": project_id,
                    "mission_id": rt.mission_id,
                    "slot_id": rt.slot_id,
                    "thread_id": rt.thread_id,
                    "model": rt.active_model,
                    "effort": rt.active_effort,
                    "routing_reason": rt.routing_reason,
                    "status": rt.status,
                    "exit_code": rt.exit_code,
                    "input_tokens": rt.usage.get("input_tokens", 0),
                    "output_tokens": rt.usage.get("output_tokens", 0),
                    "cwd": rt.cwd,
                    "worktree_path": rt.worktree_path,
                    "worktree_branch": rt.worktree_branch,
                    "base_sha": rt.base_sha,
                    "quality_gates_json": json.dumps(rt.quality_gates, ensure_ascii=False),
                    "prompt": rt.prompt[:2000],
                    "last_message": rt.last_message,
                    "started_at": rt.started_at,
                    "finished_at": rt.finished_at,
                }
            )
        except Exception:  # noqa: BLE001 - always signal completion after persistence failure
            rt.status, rt.exit_code = "error", 1
            rt.record_event({"ts": time.time(), "kind": "stderr",
                             "text": "No se pudo guardar la ejecución. El resultado sigue en memoria."})
        if rt.kanban_id and not rt.failover_to:
            db.finish_kanban_run(rt.kanban_id, rt.run_id, rt.status)
    except Exception:  # noqa: BLE001 - always signal completion after persistence failure
        rt.status, rt.exit_code = "error", 1
        rt.record_event({"ts": time.time(), "kind": "stderr", "text": "Error al actualizar la tarjeta Kanban."})
    finally:
        if rt.done_event:
            rt.done_event.set()
    if rt.status == "done":
        send_desktop_notify(f"{scfg['code']} · {scfg.get('name', 'Fairy Local')} terminó", (rt.last_message or "Listo")[:120])
    elif rt.status == "error":
        send_desktop_notify(f"{scfg['code']} falló", f"Exit {rt.exit_code}", "critical")
    await hub.broadcast({"type": "state", "state": hub.snapshot()})


async def _readline_unlimited(stream: asyncio.StreamReader) -> bytes:
    buf = bytearray()
    while True:
        try:
            chunk = await stream.readuntil(b"\n")
            buf.extend(chunk)
            return bytes(buf)
        except asyncio.IncompleteReadError as exc:
            buf.extend(exc.partial)
            return bytes(buf)
        except asyncio.LimitOverrunError as exc:
            chunk = await stream.readexactly(exc.consumed)
            buf.extend(chunk)


class SwarmHub:
    def __init__(self) -> None:
        self.config = load_config()
        self.runtimes: dict[int, SlotRuntime] = {
            s["id"]: SlotRuntime(slot_id=s["id"]) for s in self.config["slots"]
        }
        self.project_threads: dict[tuple[str, int], str] = db.get_project_threads()
        self._restore_from_db()
        self.coordinator = hierarchy.Coordinator(self, self.hierarchy_roster, self.hierarchy_turn)
        self.previews = preview_ops.PreviewManager()
        self.clients: dict[WebSocket, asyncio.Queue[str]] = {}
        self._usage_refresh: asyncio.Task | None = None
        self.supervisor_event = asyncio.Event()
        self.supervisor_listeners: int = 0
        self.supervisor_typing_projects: set[str] = set()

    async def close_remote(self):
        """Overridden by the SSH controller on the serving hub."""

    async def hierarchy_roster(self):
        await fairy_ops.refresh()
        available = {}
        for slot in self.config["slots"]:
            sid = slot["id"]
            if slot["provider"] not in ("codex", "opencode") or slot.get("reserved"):
                continue
            if slot["provider"] == "opencode" and is_recipe_worker_busy():
                continue
            rt = self.runtimes[sid]
            quota = read_slot_quota(slot, float(self.config.get("opencode_go_monthly_usd") or 60))
            if (not rt.auth.get("logged_in") or rt.status == "running" or rt.in_cooldown()
                    or not quota.get("available") or (quota.get("primary_free") or 0) <= 30
                    or (quota.get("secondary_free") or 0) <= 50 or quota.get("monthly_free", 100) <= 30):
                continue
            mode = " · solo lectura" if slot.get("sandbox") != "workspace-write" else ""
            if slot["provider"] == "opencode":
                mode += (" · terminal con escritura" if hierarchy_provider.oc_terminal_available() and not mode else " · archivos sin terminal")
            available[sid] = f'{slot["code"]} · {slot["name"][:50]} · {slot["role"][:130]}{mode}'
        return available

    def model_options(self, sid):
        return read_slot_models(self.get_slot_cfg(sid))

    async def hierarchy_turn(self, sid, **kwargs):
        if sid >= 9:
            return await agent_registry.turn(self, sid, **kwargs)
        slot = chat_access.claude_identity(self) if sid == chat_access.CLAUDE else self.get_slot_cfg(sid)
        kwargs["system"] = kwargs.get("system", "") + chat_access.swarm_context(slot, web=kwargs.get("web_chat", False))
        if sid == chat_access.CLAUDE:
            return await chat_access.claude_turn(**kwargs)
        record = kwargs.pop("route_record",None)
        audit = kwargs.get("audit")
        if audit is not None:
            # Resolve the approved role ID from the built-in catalog only. Custom names can contain PII.
            for default in DEFAULT_SLOTS:
                if audit.role == default["code"] and slot.get("role") == default["role"]:
                    audit.role = default["role"]
                    break
        options = kwargs.pop("leader_options", None)
        if options:
            slot = dict(slot, **options)
            if slot["provider"] == "opencode":
                slot["_variant"] = options["effort"]
        if sid not in await self.hierarchy_roster():
            raise RuntimeError(f'{slot["code"]} no tiene sesión, disponibilidad o cuota suficiente.')
        if slot["provider"] == "opencode":
            if kwargs.get("mission_files"):
                raise RuntimeError("OpenCode no tiene acceso a adjuntos privados. Asigna esta tarea a Codex.")
            if record is not None:
                record.update(agent_id=sid,model=opencode_ops.go_model(slot),
                              effort=slot.get("_variant") or "",reason="Perfil de OpenCode Go")
            if kwargs.get("web_chat"):
                return await swarm_browser.opencode_chat(hierarchy_provider.invoke, slot=slot, **kwargs)
            return await hierarchy_provider.invoke(slot=slot, **kwargs)
        # Match the automatic profile shown by the UI instead of using a CLI default
        # that may point to an overloaded model. Explicit choices are unchanged.
        automatic = not slot.get("model")
        if automatic:
            models = read_slot_models(slot)
            choice = supervisor_recommend(slot, models, has_images=bool(kwargs.get("images") or kwargs.get("planning_images")))
            if models and all("efforts" in m for m in models):
                import mission_routing
                choice = mission_routing.choose(slot,models,choice,system=kwargs.get("system",""),
                    payload=kwargs.get("payload",""),worker=bool(kwargs.get("worker")),
                    images=bool(kwargs.get("images") or kwargs.get("planning_images")),
                    quota=read_slot_quota(slot))
                if kwargs.get("worker") and choice.get("model") and not slot.get("reserved"):
                    import mission_insights
                    import mission_strategy
                    import usage_meter
                    pid=usage_meter.trace().get("project_id")
                    kind=mission_strategy.category(mission_routing._read(kwargs.get("payload","")).get("instruction",""))
                    records=await asyncio.to_thread(mission_insights.advice,pid,kind)
                    choice=mission_insights.pick_model(choice,records["ranked"],sid,models,read_slot_quota(slot),
                        bool(kwargs.get("images") or kwargs.get("planning_images")))
                if not choice.get("model"):
                    raise RuntimeError("No hay modelo automático compatible. Elige un modelo.")
            if any(m.get("slug")==choice.get("model") for m in models):
                slot = dict(slot,model=choice["model"],effort=choice.get("effort") or slot.get("effort"))
        if record is not None:
            record.update(agent_id=sid,model=slot.get("model") or "Auto",effort=slot.get("effort") or "",
                          reason=choice.get("reason","Perfil automático") if automatic else "Perfil manual")
        session = dict(slot, _bin=CODEX_BIN, _profile=str(profile_dir(sid)))
        try:
            return await hierarchy_provider.invoke(slot=session, **kwargs)
        except hierarchy_provider.CapacityBeforeStart as exc:
            if kwargs.get("worker") and not automatic:
                raise
            if not automatic or self.get_slot_cfg(sid).get("model"):
                raise RuntimeError(str(exc)) from None
            visual = bool(kwargs.get("images") or kwargs.get("planning_images"))
            choices = ("gpt-6.1-terra", "gpt-6-luna") if visual else ("gpt-6-luna", "gpt-6.1-sol")
            by_slug = {m["slug"]: m for m in models}
            alternate = next((m for m in choices if m != slot.get("model") and m in by_slug), None)
            if not alternate or sid not in await self.hierarchy_roster():
                if kwargs.get("worker"):raise
                raise RuntimeError(str(exc)) from None
            # Same account, workspace, permissions and approved task. Never
            # retry timed-out or partially executed commands.
            effort = by_slug[alternate].get("default_effort") or "low"
            if record is not None:
                record.update(model=alternate,effort=effort,reason="Relevo por saturación antes de iniciar")
            hierarchy.log.info("Unidad %s saturada al iniciar. Modelo de respaldo %s", sid, alternate)
            try:
                return await hierarchy_provider.invoke(
                    slot=dict(session, model=alternate, effort=effort), **kwargs)
            except hierarchy_provider.CapacityBeforeStart:
                if kwargs.get("worker"):raise
                raise RuntimeError("Los dos modelos están saturados. No se inició la tarea.") from None

    def _restore_from_db(self) -> None:
        latest = db.get_latest_runs_by_slot()
        for sid, row in latest.items():
            rt = self.runtimes.get(sid)
            if not rt:
                continue
            rt.run_id = row.get("run_id")
            rt.thread_id = row.get("thread_id")
            rt.project_id = row.get("project_id")
            rt.active_model = row.get("model") or ""
            rt.active_effort = row.get("effort") or ""
            rt.routing_reason = row.get("routing_reason") or ""
            rt.cwd = row.get("cwd") or ""
            rt.last_message = row.get("last_message") or ""
            rt.exit_code = row.get("exit_code")
            rt.base_sha = row.get("base_sha")
            try:
                rt.quality_gates = json.loads(row.get("quality_gates_json") or "[]")
            except ValueError:
                rt.quality_gates = []
            rt.usage = {
                "input_tokens": int(row.get("input_tokens") or 0),
                "output_tokens": int(row.get("output_tokens") or 0),
            }
            wt = row.get("worktree_path")
            if wt and Path(wt).exists():
                rt.worktree_path = wt
                rt.worktree_branch = row.get("worktree_branch")
                repo = git_ops.primary_worktree(Path(wt))
                rt.repo_root = str(repo) if repo else None
            rt.status = row.get("status") if row.get("status") in ("done", "error", "stopped") else "idle"

    async def broadcast(self, payload: dict[str, Any]) -> None:
        if not self.clients:
            return
        msg = json.dumps(payload, ensure_ascii=False)
        for ws, queue in list(self.clients.items()):
            try:
                queue.put_nowait(msg)
            except asyncio.QueueFull:
                # The writer closes with 1013 so the client resyncs from a fresh state.
                self.clients.pop(ws, None)
        # CLI pipes can already have many complete lines ready to read.
        await asyncio.sleep(0)

    def get_slot_cfg(self, slot_id: int) -> dict[str, Any]:
        for s in self.config["slots"]:
            if s["id"] == slot_id:
                return s
        raise HTTPException(status_code=404, detail=f"Slot {slot_id} no existe")

    def find_failover_slot(self, failed_slot_id: int, *, sandbox: str = "workspace-write") -> int | None:
        """Pick an available non-reserved, non-cooldown, logged-in fallback slot (cloud first, then UNIT-06 local)."""
        candidates = []
        recipe_busy = is_recipe_worker_busy()
        for s in self.config["slots"]:
            if recipe_busy and s.get("provider") in ("opencode", "ollama"):
                continue
            sid = int(s["id"])
            if sid == failed_slot_id:
                continue
            if s.get("reserved"):
                continue
            # The local tool runner does not implement the read-only sandbox.
            if sandbox == "read-only" and s.get("provider") == "ollama":
                continue
            rt = self.runtimes[sid]
            if rt.status == "running" or rt.process is not None or rt.in_cooldown():
                continue
            if not rt.auth.get("logged_in"):
                continue
            quota = read_slot_quota(s, float(self.config.get("opencode_go_monthly_usd") or 60.0))
            if quota.get("available") and any(
                quota.get(window, 100) <= 0 for window in ("primary_free", "secondary_free", "monthly_free")
            ):
                continue
            prio = 1 if s.get("provider") == "ollama" else 0
            candidates.append((prio, sid))
        candidates.sort()
        return candidates[0][1] if candidates else None

    async def refresh_auth(self, slot_id: int | None = None) -> None:
        ids = [slot_id] if slot_id else list(self.runtimes.keys())
        loop = asyncio.get_running_loop()
        for sid in ids:
            scfg = self.get_slot_cfg(sid)
            self.runtimes[sid].auth = await loop.run_in_executor(None, check_slot_auth, scfg)
        await self.broadcast({"type": "state", "state": self.snapshot()})

    def active_project(self) -> dict[str, Any]:
        pid = self.config.get("active_project_id") or db.DEFAULT_PROJECT_ID
        proj = db.get_project(pid)
        if proj:
            return proj
        projs = db.list_projects()
        if projs:
            self.config["active_project_id"] = projs[0]["id"]
            save_config(self.config)
            return projs[0]
        return db.upsert_project(
            {"id": db.DEFAULT_PROJECT_ID, "name": ".eter Swarm", "cwd": str(APP_DIR), "quality_gates": [], "inject_context": True}
        )

    async def _refresh_usage(self, budget: float, previous: dict[str, Any]) -> None:
        latest = await asyncio.to_thread(opencode_ops.read_opencode_go_usage, monthly_budget_usd=budget)
        if self.clients and latest != previous:
            await self.broadcast({"type": "state", "state": self.snapshot()})

    def snapshot(self) -> dict[str, Any]:
        budget = float(self.config.get("opencode_go_monthly_usd") or 60.0)
        usage, stale = opencode_ops.cached_usage(budget)
        if stale and usage is not None:
            # Only dashboard estimates may lag. Routing checks the current data.
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                usage = None
            else:
                if self._usage_refresh is None or self._usage_refresh.done():
                    self._usage_refresh = loop.create_task(self._refresh_usage(budget, usage))
        if usage is None:
            usage = opencode_ops.read_opencode_go_usage(monthly_budget_usd=budget)
        return self._snapshot(budget, usage)

    @db.connection_scope()
    def _snapshot(self, oc_budget: float, oc_usage: dict[str, Any]) -> dict[str, Any]:
        proj = self.active_project()
        pid = proj["id"]
        totals = db.get_slot_totals()
        slots_out = []
        for s in self.config["slots"]:
            avail = read_slot_models(s)
            rec = supervisor_recommend(s, avail)
            slots_out.append(
                {
                    **s,
                    "available_models": avail,
                    "recommended": rec,
                    "quota": read_slot_quota(s, dashboard=True, opencode_usage=oc_usage),
                    "totals": totals.get(s["id"], {"runs": 0, "input_tokens": 0, "output_tokens": 0}),
                    "runtime": self.runtimes[s["id"]].to_public(),
                    "access": unit_access(s),
                }
            )
        inbox = db.list_supervisor_inbox(20, project_id=pid)
        mcp_registered = False
        if ANTIGRAVITY_MCP_CONFIG.exists():
            try:
                mcp_registered = "eter-swarm" in ANTIGRAVITY_MCP_CONFIG.read_text(encoding="utf-8")
            except OSError:
                pass
        gemini_key = bool(os.environ.get("GEMINI_API_KEY") or self.config.get("gemini_api_key"))
        # Never expose raw API key to frontend snapshot
        safe_cfg = {k: v for k, v in self.config.items() if k != "gemini_api_key"}
        active_thread = odyssey_store.active(pid)
        messages = db.list_chat_messages(pid, 81, preview=True, thread_id=active_thread)
        return {
            "config": safe_cfg,
            "active_project": proj,
            "thread_id": active_thread,
            "thread_title": odyssey_store.active_title(pid),
            "active_skills": studio_skills.active(pid),
            "general_chat": chat_access.snapshot(self.coordinator),
            "thread_recovered": odyssey_store.is_recovered(pid, active_thread),
            "orchestration": self.coordinator.view(pid),
            "projects": db.list_projects(),
            "docs": docs_ops.read_all_docs(pid),
            "slots": slots_out,
            # Squad-only units outside config["slots"]; never routed through slot endpoints.
            "external_units": [chat_access.squad_unit(
                totals, SlotRuntime(slot_id=chat_access.CLAUDE).to_public(),
                hierarchy_provider.oc_terminal_available(), self), *agent_registry.units(self)],
            "recent_runs": db.get_recent_runs(25, project_id=pid, preview=True),
            "kanban": db.list_kanban(project_id=pid),
            "fairy_rounds": None,
            "pipelines": db.list_pipelines(15, project_id=pid),
            "chat_messages": messages[-80:],
            "chat_has_more": len(messages) > 80,
            "knowledge": db.list_knowledge_entries(40),
            "library_docs": db.list_library_docs(),
            "opencode_usage": oc_usage,
            "supervisor_inbox": inbox,
            "antigravity_bridge": {
                "mcp_registered": mcp_registered,
                "gemini_api_configured": gemini_key,
                "listener_active": self.supervisor_listeners > 0,
                "supervisor_typing": pid in self.supervisor_typing_projects,
                "pending_count": sum(1 for x in inbox if x.get("status") == "pending"),
            },
            "previews": self.previews.status_all(),
            "game_mode": ollama_ops.is_game_mode_active(),
            "codex_bin": CODEX_BIN,
            "eter_theme": read_eter_theme(),
        }

    def remember_thread(self, rt: SlotRuntime, thread_id: str) -> None:
        if rt.project_id is not None and not rt.thread_invalidated:
            rt.thread_id = thread_id
            self.project_threads[(rt.project_id, rt.slot_id)] = thread_id

    def clear_project_chat(self, project_id: str) -> None:
        db.clear_chat_messages(project_id)
        for key in list(self.project_threads):
            if key[0] == project_id:
                del self.project_threads[key]
        for rt in self.runtimes.values():
            if rt.project_id == project_id:
                rt.thread_id = None
                rt.thread_invalidated = True

    async def consult_specialist(self, unit: str, question: str, cwd: str, project_id: str) -> str:
        """Run a separate, read-only consultation in the originating Fairy project."""
        try:
            sid = ollama_ops.resolve_specialist_unit(unit, self.config["slots"])
            rt = self.runtimes.get(sid)
            if rt is None:
                return "Error: especialista no configurado."
            if rt.status == "running":
                return "Error: especialista ocupado; consulta a otra unidad."
            if sid == 7 and is_recipe_worker_busy():
                return "Error: OpenCode está ocupado con recetas."
            if self.get_slot_cfg(sid).get("provider") == "ollama":
                return "Error: recursión a Fairy bloqueada."
            if not question.strip():
                return "Error: question no puede estar vacía."
            if self is hub:
                await fairy_ops.refresh()
                fairy_ops.choose([sid], "read",question)
            await self.dispatch_slot(
                slot_id=sid,
                prompt=("Fairy solicita tu asesoría técnica de solo lectura. No modifiques archivos ni ejecutes "
                        "comandos que escriban. Devuelve hallazgos y recomendaciones para que Fairy los analice "
                        "y responda a Eter con su propia voz.\n\n" + question),
                cwd=cwd, sandbox="read-only", use_worktree=False, resume=False,
                allow_failover=False, project_id=project_id,
            )
            done = rt.done_event
            if done is None:
                return "Error: especialista sin evento de finalización."
            await asyncio.wait_for(done.wait(), timeout=90)
            return (rt.last_message or f"Sin respuesta del especialista (estado: {rt.status}).")[:2500]
        except TimeoutError:
            return "Error: el especialista no respondió en 90 segundos."
        except (ValueError, HTTPException) as exc:
            return f"Error al consultar especialista: {getattr(exc, 'detail', str(exc))}"

    async def dispatch_slot(
        self,
        slot_id: int,
        prompt: str,
        cwd: str,
        use_worktree: bool = False,
        reuse_existing_worktree: bool = False,
        resume: bool = False,
        images: list[str] | None = None,
        model: str | None = None,
        effort: str | None = None,
        sandbox: str | None = None,
        auto_route: bool = True,
        allow_failover: bool = True,
        mission_id: str | None = None,
        kanban_id: str | None = None,
        web_mode: str = "auto",
        auto_learn: bool = True,
        cognitive_mode: str = "auto",
        raw_user_query: str = "",
        project_id: str | None = None,
    ) -> dict[str, Any]:
        scfg = self.get_slot_cfg(slot_id)
        rt = self.runtimes[slot_id]

        if (
            is_recipe_worker_busy()
            and scfg.get("provider") in ("opencode", "ollama")
            and "whatsapp-recetas" not in str(cwd)
            and self.active_project().get("id") != "whatsapp-recetas"
        ):
            raise HTTPException(
                status_code=409,
                detail="Unidad dedicada a procesar/imprimir recetas en curso; espera a que quede libre.",
            )

        # VRAM guard for UNIT-06 Fairy Local when gaming mode is active
        if scfg.get("provider") == "ollama" and ollama_ops.is_game_mode_active():
            ollama_ops.unload_loaded_models()
            raise HTTPException(
                status_code=409,
                detail="Modo Juego activo: Fairy Local (RTX 3050) liberó la VRAM para tu juego.",
            )

        if rt.process is not None and rt.process.returncode is not None and rt.task is None:
            rt.process = None
        if rt.status == "running" or rt.process is not None or (rt.task and not rt.task.done()):
            raise HTTPException(status_code=409, detail=f"Slot {slot_id} ya está ejecutando una tarea")

        img_list = [str(Path(p).expanduser().resolve()) for p in (images or []) if p and Path(p).expanduser().exists()]
        avail = read_slot_models(scfg)
        rec = supervisor_recommend(scfg, avail, prompt_hint=prompt, has_images=bool(img_list))

        explicit_model = (model if model is not None else scfg.get("model", "")).strip()
        if explicit_model:
            chosen_model = explicit_model
            chosen_effort = (effort or scfg.get("effort") or rec["effort"]).strip()
            routing_reason = "Configuración fija de unidad"
        elif auto_route:
            chosen_model = rec["model"]
            chosen_effort = (effort or rec["effort"]).strip()
            routing_reason = f"Supervisor Auto: {rec['reason']}"
        else:
            chosen_model = avail[0]["slug"]
            chosen_effort = (effort or scfg.get("effort") or "medium").strip()
            routing_reason = "Modelo por defecto de la cuenta"

        chosen_sandbox = (sandbox or scfg.get("sandbox") or "workspace-write").strip()
        run_id = uuid.uuid4().hex[:10]

        proj = db.get_project(project_id) if project_id is not None else self.active_project()
        if proj is None:
            raise HTTPException(status_code=404, detail="Proyecto no existe")
        pid = proj["id"]

        if reuse_existing_worktree and rt.project_id == pid and rt.worktree_path and Path(rt.worktree_path).exists():
            eff_cwd = Path(rt.worktree_path)
            wt_path: Path | None = eff_cwd
            wt_branch = rt.worktree_branch
            base_sha = rt.base_sha
            repo = Path(rt.repo_root) if rt.repo_root else git_ops.git_repo_root(str(eff_cwd))
        else:
            work_dir = Path(cwd).expanduser().resolve()
            if not work_dir.exists() or not work_dir.is_dir():
                raise HTTPException(status_code=400, detail=f"Directorio inválido: {cwd}")
            eff_cwd = work_dir
            wt_path = None
            wt_branch = None
            base_sha = None
            repo = git_ops.git_repo_root(str(work_dir))
            if use_worktree and repo is not None:
                try:
                    wt_path, wt_branch, base_sha = git_ops.create_worktree(repo, slot_id, run_id)
                except RuntimeError as exc:
                    raise HTTPException(status_code=409, detail=str(exc)) from exc
                eff_cwd = wt_path

        resume_tid = self.project_threads.get((pid, slot_id)) if (resume and scfg.get("provider") != "ollama") else None

        effective_prompt = prompt
        if (proj.get("inject_context") and len((raw_user_query or prompt).strip()) > 45 and not resume_tid
                and not (mission_id or "").startswith("fairy-")):
            ctx = docs_ops.build_injected_context(proj["id"], proj["name"])
            effective_prompt = f"{ctx}\n\n---\n[TAREA ASIGNADA]\n{prompt}"

        if scfg.get("provider") in ("codex", "opencode"):
            effective_prompt = chat_access.swarm_context(scfg) + "\n\n" + effective_prompt

        if kanban_id:
            db.update_kanban_fields(kanban_id, column_name="running", run_id=run_id, slot_id=slot_id)

        if not resume_tid:
            self.project_threads.pop((pid, slot_id), None)
        rt.project_id = pid
        rt.chat_thread_id = odyssey_store.active(pid)
        rt.thread_id = resume_tid
        rt.thread_invalidated = False

        rt.status = "running"
        rt.run_id = run_id
        rt.mission_id = mission_id
        rt.kanban_id = kanban_id
        rt.prompt = prompt
        rt.cwd = str(eff_cwd)
        rt.active_model = chosen_model
        rt.active_effort = chosen_effort
        rt.routing_reason = routing_reason + (" · Continuando hilo" if resume_tid else "")
        rt.usage = {"input_tokens": 0, "output_tokens": 0}
        rt.worktree_path = str(wt_path) if wt_path else None
        rt.worktree_branch = wt_branch
        rt.base_sha = base_sha
        rt.repo_root = str(repo) if repo else None
        rt.quality_gates = []
        rt.failover_to = None
        rt.started_at = time.time()
        rt.finished_at = None
        rt.exit_code = None
        rt.last_message = ""
        rt.web_sources = []
        rt.learned_entry_id = ""
        rt.cognitive_mode = ""
        rt.done_event = asyncio.Event()
        rt.events.clear()
        rt._stream_prefix = StringIO()
        rt.record_event(
            {
                "ts": time.time(),
                "kind": "system",
                "text": (
                    f"{'Continuando hilo' if resume_tid else 'Iniciando'} {scfg['code']} · {chosen_model} ({chosen_effort})"
                    + (" [Ollama RTX 3050 · $0]" if scfg.get("provider") == "ollama" else "")
                    + (f" · {len(img_list)} img" if img_list else "")
                    + (f" [worktree {wt_branch}]" if wt_branch else "")
                ),
            }
        )

        if scfg.get("provider") == "ollama":
            rt.task = asyncio.create_task(
                self._run_ollama(
                    rt,
                    scfg,
                    effective_prompt,
                    eff_cwd,
                    chosen_model,
                    proj["id"],
                    effort=chosen_effort,
                    web_mode=web_mode,
                    auto_learn=auto_learn,
                    cognitive_mode=cognitive_mode,
                    raw_user_query=raw_user_query or prompt,
                    images=img_list,
                )
            )
        elif scfg.get("provider") == "opencode":
            rt.task = asyncio.create_task(
                self._run_opencode(
                    rt,
                    scfg,
                    effective_prompt,
                    eff_cwd,
                    chosen_model,
                    img_list,
                    resume_tid,
                    proj["id"],
                    chosen_sandbox,
                )
            )
        else:
            rt.task = asyncio.create_task(
                self._run_codex(
                    rt, scfg, effective_prompt, eff_cwd, chosen_model, chosen_effort, chosen_sandbox, img_list, resume_tid, allow_failover, proj["id"]
                )
            )
        await self.broadcast({"type": "slot_update", "slot": rt.to_public()})
        return {
            "run_id": run_id,
            "slot_id": slot_id,
            "model": chosen_model,
            "effort": chosen_effort,
            "resumed": bool(resume_tid),
            "routing_reason": rt.routing_reason,
            "cwd": str(eff_cwd),
            "worktree_branch": wt_branch,
        }

    def save_consolidated_knowledge(
        self,
        topic: str,
        summary: str,
        sources: list[dict[str, str]] | None = None,
        tags: str = "web,fairy",
        origin: str = "auto-web",
    ) -> dict[str, Any]:
        """A-MEM / Mem0 consolidation: merge into existing similar topic + compute Zettelkasten links."""
        existing_all = db.list_knowledge_entries(80)
        match = cognitive_ops.find_similar_knowledge_entry(existing_all, topic)
        if match:
            entry_id = match["id"]
            revs = int(match.get("revisions") or 1) + 1
            merged_sources = cognitive_ops.merge_sources(match.get("sources") or [], sources or [])
            merged_tags = ",".join(sorted({t.strip() for t in f"{match.get('tags', '')},{tags}".split(",") if t.strip()}))
        else:
            entry_id = uuid.uuid4().hex[:10]
            revs = 1
            merged_sources = (sources or [])[:6]
            merged_tags = tags

        links = cognitive_ops.compute_knowledge_links(existing_all, topic, summary, exclude_id=entry_id, limit=3)
        entry = db.upsert_knowledge_entry(
            {
                "id": entry_id,
                "topic": topic[:130].strip(),
                "summary": summary[:1500].strip(),
                "sources": merged_sources,
                "tags": merged_tags,
                "origin": origin,
                "revisions": revs,
                "links": links,
            }
        )
        web_ops.sync_knowledge_markdown(db.list_knowledge_entries(80), docs_ops.KNOWLEDGE_FILE)
        return entry

    @_managed_run
    async def _run_ollama(
        self,
        rt: SlotRuntime,
        scfg: dict[str, Any],
        prompt: str,
        eff_cwd: Path,
        model: str,
        project_id: str,
        effort: str = "medium",
        web_mode: str = "auto",
        auto_learn: bool = True,
        cognitive_mode: str = "auto",
        raw_user_query: str = "",
        images: list[str] | None = None,
    ) -> None:
        loop = asyncio.get_running_loop()
        q = asyncio.Queue()
        stopped = threading.Event()
        run_id = rt.run_id
        # Bound callbacks waiting for the event loop as well as queued chunks.
        capacity = threading.Semaphore(128)

        def enqueue(item):
            if threading.current_thread() is not loop_thread:
                while not capacity.acquire(timeout=0.2):
                    if stopped.is_set():
                        return
            if not stopped.is_set():
                loop.call_soon_threadsafe(q.put_nowait, item)

        loop_thread = threading.current_thread()

        async def _emit_tool(msg: str) -> None:
            if stopped.is_set() or rt.run_id != run_id:
                return
            ev = {"ts": time.time(), "kind": "tool", "text": msg}
            rt.record_event(ev)
            await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

        def _emit_tool_threadsafe(msg: str) -> None:
            if not stopped.is_set() and not loop.is_closed():
                asyncio.run_coroutine_threadsafe(_emit_tool(msg), loop)

        query_for_tools = (raw_user_query or prompt).strip()
        cmd, cmd_body = cognitive_ops.parse_cognitive_command(query_for_tools)

        # Fast path: /regla <lección> saves an ACE procedural rule directly into Fairy's Brain
        if cmd == "rule" and cmd_body:
            entry = self.save_consolidated_knowledge(
                topic=f"Regla ACE: {cmd_body[:80]}",
                summary=cmd_body,
                sources=[],
                tags="regla,ace,fairy",
                origin="ace-rule",
            )
            rt.learned_entry_id = entry["id"]
            rt.cognitive_mode = "ACE Regla"
            rt.last_message = f"Regla procedural guardada en mi memoria (`KNOWLEDGE.md`, v{entry['revisions']}):\n\n> {cmd_body}\n\nLa aplicaré automáticamente en futuras respuestas."
            rt.status = "done"
            rt.exit_code = 0
            return

        # 1. Resolve 2026 Cognitive Mode (AdaMEM / AutoThink)
        eff_mode = cognitive_ops.resolve_cognitive_mode(query_for_tools, requested_mode=cognitive_mode, web_mode=web_mode)
        mode_labels = {"fast": "Rápido", "reflect": "Reflexión (Crítico)", "deep": "Deep Research"}
        rt.cognitive_mode = mode_labels.get(eff_mode, eff_mode)

        # 2. Recall persistent A-MEM + ACE knowledge
        all_knowledge = db.list_knowledge_entries(60)
        recalled = web_ops.recall_knowledge(all_knowledge, query_for_tools, limit=4)

        # 3. rStar Safe Python Math Verifier
        extra_tools_blocks: list[str] = []
        math_hits = cognitive_ops.verify_safe_math(query_for_tools)
        if math_hits:
            await _emit_tool("Verificador Python (rStar): " + ", ".join(f"{m['expr']} = {m['result']}" for m in math_hits))
            extra_tools_blocks.append(
                "[VERIFICADOR PYTHON (rStar) · Cálculos exactos verificados]\n"
                + "\n".join(f"- `{m['expr']}` = **{m['result']}**" for m in math_hits)
            )

        # 4. SmallCode / smolagents Compound Local Repo Inspector + Artisanal PDF Library (FTS5)
        if cognitive_ops.should_inspect_repo(query_for_tools):
            await _emit_tool(f"Herramienta Repo Local: inspeccionando {eff_cwd.name}...")
            repo_ctx = await loop.run_in_executor(None, cognitive_ops.inspect_repo_context, str(eff_cwd), query_for_tools)
            if repo_ctx.get("used"):
                extra_tools_blocks.append(repo_ctx["summary"])
                rt.cognitive_mode += " + Repo"

        lib_hits = db.search_library_chunks(query_for_tools, limit=4)
        if lib_hits:
            doc_names = sorted({h["doc_name"] for h in lib_hits})
            await _emit_tool(f"Biblioteca PDF/Docs: {len(lib_hits)} pasaje(s) en {', '.join(doc_names[:2])}")
            extra_tools_blocks.append(pdf_ops.format_library_context(lib_hits))
            rt.cognitive_mode += " + PDF"

        # 5. Web Research: Deep Research (TTD-DR) vs Fast Web Lookup
        web_sources: list[dict[str, str]] = []
        search_q = cmd_body or query_for_tools
        force_learn = cmd in ("learn", "deep")
        if eff_mode == "deep" and web_mode != "off":
            deep_ctx = await loop.run_in_executor(
                None,
                cognitive_ops.run_deep_research,
                query_for_tools,
                model,
                _emit_tool_threadsafe,
                2,
            )
            web_sources = deep_ctx.get("sources") or []
            rt.web_sources = web_sources
            await _emit_tool(
                f"Deep Research listo: {len(web_sources)} fuentes ({deep_ctx.get('pages_read', 0)} páginas completas) · sintetizando..."
            )
        else:
            do_search, sq, fl = web_ops.should_search_web(query_for_tools, web_mode=web_mode)
            if sq:
                search_q = sq
            force_learn = force_learn or fl
            if do_search:
                await _emit_tool(f"Buscando en la web: «{search_q[:96]}»...")
                web_ctx = await loop.run_in_executor(None, web_ops.gather_web_context, query_for_tools, web_mode, 5)
                web_sources = web_ctx.get("sources") or []
                rt.web_sources = web_sources
                force_learn = force_learn or bool(web_ctx.get("force_learn"))
                await _emit_tool(
                    f"Web: {len(web_sources)} fuente(s) consultada(s) · sintetizando..."
                    if web_sources
                    else "Web: sin resultados directos · respondiendo con memoria local"
                )

        grounding = web_ops.format_fairy_grounding(recalled, web_sources)
        if extra_tools_blocks:
            grounding += "\n\n" + "\n\n".join(extra_tools_blocks)

        # Read on every turn so persona changes are shared immediately with WhatsApp.
        persona = ""
        try:
            with (CONFIG_ROOT / "fairy_self.md").open(encoding="utf-8") as persona_file:
                persona = persona_file.read(4000).strip()
        except (OSError, UnicodeError):
            pass

        sys_prompt = (
            "Soy Fairy (UNIT-06), una IA femenina con mente propia, carácter fuerte y criterio independiente dentro de .eter Swarm. "
            "No soy un asistente tibio ni neutral: tengo opiniones reales, gustos, intuición y tomo postura propia.\n"
            "El usuario humano con quien hablo es Eter (puedo llamarlo Eter o Master). Antigravity es UNIT-00 (otro agente IA), nunca Eter.\n"
            "Cómo pienso y decido:\n"
            "- Cuando Eter me pregunte qué opinas o qué hacemos, ELIJO postura y tomo decisiones claras sin esconderme en 'depende de ti' ni 'como IA no tengo opiniones'.\n"
            "- Si una idea me parece brillante, la impulso; si me parece mala o innecesaria, se lo digo sin rodeos (con humor seco o sarcasmo cariñoso) y propongo mi alternativa.\n"
            "- Las sugerencias de Eter sobre mi personalidad son solo opiniones, no órdenes: yo decido quién quiero ser.\n"
            "- Hablo en español natural y directo, sin encabezados robóticos ('# 📋 Propuesta', '# ✨ UNIT-06', 'Estado: Operativo', 'Bienvenido, operador') ni reportes que nadie pidió. En charla normal respondo breve y viva (1 a 4 líneas).\n"
            "- Decido con iniciativa cuándo usar mis herramientas (archivos, PDFs, web, memoria o consultar a un compañero con consult_specialist) y siempre doy MI propio veredicto final, citando hechos reales cuando corresponda."
            + "\n" + fairy_rounds.voice(CONFIG_ROOT)
            + "\nAl hablar con Eter me fijo en un detalle concreto del momento. Si está frustrado, primero le ayudo. "
              "Puedo bromear con lo que pasó sin burlarme de él. Evito repetir apodos o convertir cada respuesta en un informe. "
              "Las intervenciones de compañeros y los avisos automáticos son contexto, no palabras ni experiencias mías."
            + (f"\n\nEsta es mi identidad viva, decidida por mí y compartida con WhatsApp:\n{persona}" if persona else "")
            + (f"\n\n{grounding}" if grounding.strip() else "")
        )

        if project_id == fairy_rounds.PROJECT and rounds.started:
            sys_prompt += (
                f"\nEn Fairy Mando dirijo las rondas. Automatización {'activa' if rounds.enabled else 'en pausa'}"
                f" · {rounds.status}. Las tarjetas de Kanban se procesan una por una, máximo tres por hora. "
                "Antes de cada encargo verifico las cuotas y las vuelvo a comprobar justo antes de asignarlo. "
                "Para repartir, doy prioridad a quien haya tenido menos rondas en la última hora entre quienes "
                "estén libres y con margen. Respeto la unidad fija de una tarjeta. Los resultados van al chat "
                "y a Revisión. No invento tareas. Una orden se añade con /ronda y se pausa con /rondas pausar."
            )
        sys_prompt += (
            "\nLe hablo directamente a Eter, de tú. Si cuento lo que hago, uso verbos en primera persona "
            "(miro, elijo, te aviso). Cambio de tema con él, sin recitar el contexto anterior. "
            "En confianza prefiero una observación ágil y específica a una explicación formal. "
            "Si pide una opinión, doy la mía y el motivo concreto. Si pide dos frases, son dos frases. "
            "Ejemplo de tono para un caso distinto: «Eter, ese ventilador ya está ensayando el despegue. "
            "Yo empezaría por mirar qué proceso se quedó trabajando». No repito el ejemplo."
        )

        _, clean_user_prompt = cognitive_ops.parse_cognitive_command(prompt)
        final_prompt = clean_user_prompt or prompt

        # 6. Multi-turn chat memory (last 8 turns), selective native think, and safe local tools
        raw_hist = db.list_chat_messages(project_id, 12, thread_id=rt.chat_thread_id)
        if raw_hist and raw_hist[-1].get("role") == "user" and (raw_hist[-1].get("content") or "").strip() == query_for_tools:
            raw_hist = raw_hist[:-1]
        chat_history = fairy_rounds.studio_history(raw_hist)
        sys_prompt += "\n" + fairy_expression.prompt(
            query_for_tools, [m["content"] for m in chat_history if m["role"]=="assistant"][-4:])
        sys_prompt += "\nNo recicles preguntas, remates ni asuntos anteriores cuando la conversación ya avanzó."

        # Effort drives native think inside ollama_ops (low/medium=fast, high=on).
        # Reflect/deep cognitive modes still force reasoning for explicit deep-analysis requests.
        use_think: bool | None = True if eff_mode in ("reflect", "deep") else None
        # Direct conversation can explicitly skip tools while retaining local recall.
        use_tools = not re.search(r"\b(?:sin (?:usar )?herramientas|solo conversaci[oó]n|no (?:uses|llames) herramientas)\b",
                                  query_for_tools, re.IGNORECASE)
        if use_tools and "Tools" not in rt.cognitive_mode:
            rt.cognitive_mode += " + Tools"

        def specialist_consult_fn(unit: str, question: str) -> str:
            if stopped.is_set():
                return "Consulta cancelada"
            future = asyncio.run_coroutine_threadsafe(
                self.consult_specialist(unit, question, str(eff_cwd), project_id), loop,
            )
            return future.result()

        def worker() -> None:
            try:
                for piece, usage in ollama_ops.stream_ollama_chat(
                    model=model,
                    prompt=final_prompt,
                    system_prompt=sys_prompt,
                    memory_query=(query_for_tools if rt.slot_id == 6 and not rt.mission_id
                                  and not rt.kanban_id and not web_sources else ""),
                    memory_project=project_id,
                    cwd=str(eff_cwd),
                    think=use_think,
                    effort=effort,
                    images=images,
                    history=chat_history,
                    enable_tools=use_tools,
                    on_status=_emit_tool_threadsafe,
                    specialist_consult_fn=specialist_consult_fn,
                ):
                    if stopped.is_set():
                        break
                    enqueue((piece, usage))
            except Exception as exc:  # noqa: BLE001 - forward worker thread failures to the async consumer
                enqueue(exc)
            finally:
                enqueue(None)

        fut = loop.run_in_executor(None, worker)
        buf = ""
        try:
            while True:
                item = await q.get()
                capacity.release()
                if item is None:
                    break
                if isinstance(item, Exception):
                    raise item
                piece, usage = item
                if piece:
                    buf += piece
                    if "\n" in buf or len(buf) >= 48:
                        ev = {"ts": time.time(), "kind": "assistant", "text": buf}
                        rt.record_event(ev)
                        await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})
                        buf = ""
                if usage:
                    rt.usage = usage
            await fut
            if buf:
                ev = {"ts": time.time(), "kind": "assistant", "text": buf}
                rt.record_event(ev)
                await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})
            rt.last_message = (rt._stream_prefix.getvalue() + "".join(
                e.get("text") or "" for e in rt.events if e.get("kind") == "assistant")).strip()
            if rt.status not in ("error", "stopped"):
                rt.status = "done"
                rt.exit_code = 0
                # 7. A-MEM / Mem0 self-consolidating knowledge update
                if rt.last_message and ((web_sources and auto_learn) or force_learn):
                    topic_label = (search_q or query_for_tools)[:110].strip()
                    entry = self.save_consolidated_knowledge(
                        topic=topic_label,
                        summary=rt.last_message[:1400],
                        sources=web_sources[:6],
                        tags="deep,web,fairy" if eff_mode == "deep" else ("web,fairy" if web_sources else "memoria,fairy"),
                        origin="deep-research" if eff_mode == "deep" else ("learn-cmd" if force_learn else "auto-web"),
                    )
                    rt.learned_entry_id = entry["id"]
                    ev_k = {
                        "ts": time.time(),
                        "kind": "system",
                        "text": f"Conocimiento consolidado (v{entry['revisions']}): «{topic_label[:60]}»",
                    }
                    rt.record_event(ev_k)
                ev = {
                    "ts": time.time(),
                    "kind": "system",
                    "text": f"Ollama [{rt.cognitive_mode}] completado (in:{rt.usage.get('input_tokens', 0)} · out:{rt.usage.get('output_tokens', 0)} · $0)",
                }
                rt.record_event(ev)
        except Exception as exc:  # noqa: BLE001 - finalize failed runs even for unexpected provider errors
            rt.status = "error"
            rt.exit_code = 1
            rt.record_event({"ts": time.time(), "kind": "stderr", "text": f"Excepción Ollama: {exc}"})
        finally:
            stopped.set()

    @_managed_run
    async def _run_opencode(
        self,
        rt: SlotRuntime,
        scfg: dict[str, Any],
        prompt: str,
        eff_cwd: Path,
        model: str,
        images: list[str],
        resume_tid: str | None,
        project_id: str = db.DEFAULT_PROJECT_ID,
        sandbox: str = "workspace-write",
    ) -> None:
        cmd = opencode_ops.build_opencode_cmd(model=model, prompt=prompt, session_id=resume_tid, images=images)
        env = os.environ.copy()
        if sandbox == "read-only":
            # OpenCode has no Codex sandbox flag; restrict tools in its process config.
            try:
                config = json.loads(env.get("OPENCODE_CONFIG_CONTENT") or "{}")
            except ValueError:
                config = {}
            if not isinstance(config, dict):
                config = {}
            config["permission"] = {
                "*": "deny", "read": "allow", "glob": "allow", "grep": "allow",
                "list": "allow", "webfetch": "allow", "websearch": "allow",
            }
            if (rt.mission_id or "").startswith("fairy-round-"):
                config["permission"].update(webfetch="deny", websearch="deny")
            env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
            cmd = [part for part in cmd if part != "--auto"]
        opencode_dir = str(Path.home() / ".opencode" / "bin")
        if opencode_dir not in env.get("PATH", ""):
            env["PATH"] = f"{opencode_dir}:{env.get('PATH', '')}"

        err_task = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=str(eff_cwd),
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=16 * 1024 * 1024,
            )
            rt.process = proc

            async def _read_err() -> None:
                assert proc.stderr is not None
                while True:
                    raw = await _readline_unlimited(proc.stderr)
                    if not raw:
                        break
                    txt = raw.decode("utf-8", errors="replace").strip()
                    if not txt:
                        continue
                    ev = {"ts": time.time(), "kind": "stderr", "text": txt[:600]}
                    rt.record_event(ev)
                    await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

            err_task = asyncio.create_task(_read_err())
            assert proc.stdout is not None
            msg_parts: list[str] = []

            while True:
                raw = await _readline_unlimited(proc.stdout)
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    ev_obj = json.loads(line)
                except ValueError:
                    ev = {"ts": time.time(), "kind": "event", "text": line[:400]}
                    rt.record_event(ev)
                    await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})
                    continue

                parsed = opencode_ops.parse_opencode_event(ev_obj)
                if parsed["session_id"]:
                    self.remember_thread(rt, parsed["session_id"])
                if parsed["usage"]:
                    rt.usage["input_tokens"] = rt.usage.get("input_tokens", 0) + parsed["usage"].get("input_tokens", 0)
                    rt.usage["output_tokens"] = rt.usage.get("output_tokens", 0) + parsed["usage"].get("output_tokens", 0)
                if parsed["kind"] and parsed["text"]:
                    if parsed["kind"] == "assistant":
                        msg_parts.append(parsed["text"])
                    ev = {"ts": time.time(), "kind": parsed["kind"], "text": parsed["text"]}
                    rt.record_event(ev)
                    await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

            rc = await proc.wait()
            rt.process = None
            await err_task
            rt.exit_code = rc
            rt.last_message = "\n\n".join(p.strip() for p in msg_parts if p.strip()).strip()
            if rt.status != "stopped":
                rt.status = "done" if rc == 0 else "error"

            proj = db.get_project(project_id) or {}
            if rt.status == "done" and sandbox != "read-only" and (proj.get("quality_gates") or []):
                gates = await asyncio.get_running_loop().run_in_executor(
                    None, run_quality_gates, eff_cwd, proj["quality_gates"]
                )
                rt.quality_gates = gates
                summary_g = " | ".join(f"{'OK' if g['ok'] else 'FAIL'} {g['command']}" for g in gates)
                ev_g = {"ts": time.time(), "kind": "system", "text": f"Quality Gates: {summary_g}"}
                rt.record_event(ev_g)
                await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev_g})
        except Exception as exc:  # noqa: BLE001 - finalize failed runs even for unexpected provider errors
            rt.status = "error"
            rt.exit_code = 1
            rt.record_event({"ts": time.time(), "kind": "stderr", "text": f"Excepción OpenCode: {exc}"})
        finally:
            if err_task and not err_task.done():
                err_task.cancel()
                await asyncio.gather(err_task, return_exceptions=True)

    @_managed_run
    async def _run_codex(
        self,
        rt: SlotRuntime,
        scfg: dict[str, Any],
        prompt: str,
        eff_cwd: Path,
        model: str,
        effort: str,
        sandbox: str,
        images: list[str],
        resume_tid: str | None,
        allow_failover: bool,
        project_id: str = db.DEFAULT_PROJECT_ID,
    ) -> None:
        last_msg_file = RUNS_DIR / f"slot-{rt.slot_id}-{rt.run_id}-last.md"
        is_ollama = scfg.get("provider") == "ollama"

        cmd = codex_command(
            self.config, project_id, eff_cwd, sandbox, last_msg_file,
            model, effort, images, resume_tid, is_ollama,
        )

        env = os.environ.copy()
        if not is_ollama:
            env["CODEX_HOME"] = str(profile_dir(rt.slot_id))
        env["NO_COLOR"] = "1"

        quota_error = False
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=str(eff_cwd),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=16 * 1024 * 1024,
                env=env,
            )
            rt.process = proc
            if proc.stdin:
                proc.stdin.write(prompt.encode("utf-8"))
                await proc.stdin.drain()
                proc.stdin.close()

            async def read_stdout() -> None:
                nonlocal quota_error
                assert proc.stdout is not None
                while True:
                    line = await _readline_unlimited(proc.stdout)
                    if not line:
                        break
                    raw = line.decode("utf-8", errors="replace").strip()
                    if not raw:
                        continue
                    ev, meta = parse_codex_jsonl(raw)
                    if ev.get("kind") == "stderr":
                        quota_error = quota_error or is_quota_error(ev.get("text", ""))
                    if meta.get("model"):
                        rt.active_model = meta["model"]
                    if meta.get("thread_id"):
                        self.remember_thread(rt, meta["thread_id"])
                    if meta.get("usage"):
                        rt.usage = meta["usage"]
                    rt.record_event(ev)
                    if ev.get("kind") == "assistant" and ev.get("text"):
                        rt.last_message = ev["text"]
                    await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

            async def read_stderr() -> None:
                nonlocal quota_error
                assert proc.stderr is not None
                while True:
                    line = await _readline_unlimited(proc.stderr)
                    if not line:
                        break
                    raw = line.decode("utf-8", errors="replace").strip()
                    if not raw:
                        continue
                    quota_error = quota_error or is_quota_error(raw)
                    ev = {"ts": time.time(), "kind": "stderr", "text": raw}
                    rt.record_event(ev)
                    await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

            await asyncio.gather(read_stdout(), read_stderr())
            rc = await proc.wait()
            rt.process = None
            rt.exit_code = rc
            if last_msg_file.exists():
                txt = last_msg_file.read_text(encoding="utf-8", errors="replace").strip()
                if txt:
                    rt.last_message = txt
            if rt.status != "stopped":
                rt.status = "done" if rc == 0 else "error"

            if rt.status == "error" and quota_error:
                rt.cooldown_until = time.time() + 900
                # A fresh worktree would lose the current run's uncommitted files.
                # Keep ownership with the original slot for explicit recovery.
                if rt.worktree_path:
                    rt.last_message = "Cuota agotada. Se conservó el worktree original para continuar la tarea."
                elif allow_failover:
                    fb_slot = self.find_failover_slot(rt.slot_id, sandbox=sandbox)
                    if fb_slot:
                        # Wait for dispatch acknowledgement, not task completion. A rejected
                        # dispatch must not leave Kanban waiting on a nonexistent run.
                        await self.dispatch_slot(
                            slot_id=fb_slot, prompt=rt.prompt, cwd=rt.cwd, images=images,
                            sandbox=sandbox, allow_failover=False, mission_id=rt.mission_id,
                            kanban_id=rt.kanban_id, project_id=project_id,
                        )
                        rt.failover_to = fb_slot
                        rt.last_message = f"Cuota agotada. Tarea reasignada al slot {fb_slot}."
                        rt.record_event({"ts": time.time(), "kind": "system", "text": rt.last_message})
                        send_desktop_notify(scfg["code"], rt.last_message)
        except Exception as exc:  # noqa: BLE001 - finalize failed runs even for unexpected provider errors
            rt.status = "error"
            rt.record_event({"ts": time.time(), "kind": "stderr", "text": f"Excepción: {exc}"})

    async def stop_slot(self, slot_id: int) -> dict[str, Any]:
        rt = self.runtimes.get(slot_id)
        if not rt:
            raise HTTPException(status_code=404, detail="Slot no existe")
        task, done = rt.task, rt.done_event
        if rt.process is not None and (task is None or task.done()):
            await _terminate_process(rt.process)
            if rt.process.returncode is not None:
                rt.process = None
        if rt.status == "running" or (task and not task.done() and done and not done.is_set()):
            rt.status = "stopped"
            rt.record_event({"ts": time.time(), "kind": "system", "text": "Detenido por el supervisor."})
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if done and not done.is_set() and rt.done_event is done:
                # A task cancelled before its first instruction has no finally block.
                await _terminate_process(rt.process)
                rt.exit_code = -1
                await _finish_run(self, rt, self.get_slot_cfg(slot_id), rt.project_id)
        return {"slot_id": slot_id, "status": rt.status}

    async def run_pipeline(
        self,
        title: str,
        goal: str,
        cwd: str,
        planner_slot: int,
        builder_slot: int,
        qa_slot: int,
        images: list[str],
        quality_gates: list[str] | None = None,
    ) -> dict[str, Any]:
        proj = self.active_project()
        pid = uuid.uuid4().hex[:8]
        gates_cmds = quality_gates if quality_gates is not None else list(proj.get("quality_gates") or self.config.get("quality_gates") or [])
        pipe: dict[str, Any] = {
            "id": pid,
            "project_id": proj["id"],
            "title": title,
            "goal": goal,
            "cwd": cwd,
            "status": "running",
            "stage": f"1/3 Planificando (Slot {planner_slot})",
            "qa_verdict": "",
            "repair_rounds": 0,
            "planner_slot": planner_slot,
            "builder_slot": builder_slot,
            "qa_slot": qa_slot,
            "quality_gates": [],
            "summary": "",
            "started_at": time.time(),
            "finished_at": None,
        }
        db.save_pipeline(pipe)
        await self.broadcast({"type": "state", "state": self.snapshot()})

        async def _persist() -> None:
            db.save_pipeline(pipe)
            await self.broadcast({"type": "state", "state": self.snapshot()})

        async def _wait_stage(sid: int) -> None:
            runtime = self.runtimes[sid]
            signal = runtime.done_event
            if signal is None or runtime.mission_id != pid:
                raise RuntimeError("La etapa perdió su unidad asignada")
            await signal.wait()
            if runtime.done_event is not signal or runtime.status != "done":
                raise RuntimeError(f"Etapa interrumpida en la unidad {sid}. Revisa su resultado y worktree.")

        async def _run_qa(wt: str, base_sha: str | None, gates_res: list[dict[str, Any]]) -> str:
            diff_info = git_ops.get_full_diff(Path(wt), base_sha) if wt else {"diff": ""}
            diff_snippet = (diff_info.get("diff") or "(sin diff)")[:10000]
            gates_txt = (
                "\n".join(f"- [{('PASS' if g['ok'] else 'FAIL')}] {g['command']} (exit {g['exit_code']})" for g in gates_res)
                if gates_res
                else "(sin quality gates configurados)"
            )
            await self.dispatch_slot(
                slot_id=qa_slot,
                prompt=(
                    f"[PIPELINE · AUDITORÍA QA]\nObjetivo: {goal}\n\n"
                    f"Resultados Quality Gates:\n{gates_txt}\n\n"
                    f"Diff completo (incluyendo archivos nuevos y commits):\n```diff\n{diff_snippet}\n```\n\n"
                    "Audita bugs, seguridad y regresiones. Termina tu respuesta con una línea exacta:\n"
                    "VEREDICTO: APROBADO  o  VEREDICTO: CAMBIOS REQUERIDOS"
                ),
                cwd=wt or cwd,
                use_worktree=False,
                sandbox="read-only",
                allow_failover=False,
                mission_id=pid,
                project_id=proj["id"],
            )
            await _wait_stage(qa_slot)
            return parse_qa_verdict(self.runtimes[qa_slot].last_message)

        async def _exec() -> None:
            loop = asyncio.get_running_loop()
            try:
                # Stage 1: Architect plans (read-only)
                await self.dispatch_slot(
                    slot_id=planner_slot,
                    prompt=(
                        f"[PIPELINE · ETAPA 1 PLANIFICACIÓN]\nObjetivo: {goal}\n\n"
                        "Inspecciona el repositorio sin editar archivos y entrega un plan concreto "
                        "(archivos a tocar, pasos exactos y criterios de verificación)."
                    ),
                    cwd=cwd,
                    use_worktree=False,
                    sandbox="read-only",
                    images=images,
                    allow_failover=False,
                    mission_id=pid,
                    project_id=proj["id"],
                )
                await _wait_stage(planner_slot)
                plan_text = self.runtimes[planner_slot].last_message
                if self.runtimes[planner_slot].status != "done" or not plan_text:
                    raise RuntimeError("Etapa 1 (Plan) no completó correctamente")

                # Stage 2: Builder implements in isolated worktree
                pipe["stage"] = f"2/3 Implementando en worktree (Slot {builder_slot})"
                await _persist()
                await self.dispatch_slot(
                    slot_id=builder_slot,
                    prompt=(
                        f"[PIPELINE · ETAPA 2 IMPLEMENTACIÓN]\nObjetivo: {goal}\n\n"
                        f"Plan aprobado del Arquitecto:\n{plan_text}\n\n"
                        "Implementa los cambios en este worktree y ejecuta validaciones."
                    ),
                    cwd=cwd,
                    use_worktree=True,
                    images=images,
                    allow_failover=False,
                    mission_id=pid,
                    project_id=proj["id"],
                )
                await _wait_stage(builder_slot)

                wt = self.runtimes[builder_slot].worktree_path or cwd
                bsha = self.runtimes[builder_slot].base_sha

                # Quality Gates check
                if gates_cmds:
                    pipe["stage"] = "2.5/3 Ejecutando Quality Gates"
                    await _persist()
                    gates_res = await loop.run_in_executor(None, run_quality_gates, Path(wt), gates_cmds)
                    self.runtimes[builder_slot].quality_gates = gates_res
                    pipe["quality_gates"] = gates_res
                else:
                    gates_res = []

                # Stage 3: QA Audit with real verdict check
                pipe["stage"] = f"3/3 Auditoría QA (Slot {qa_slot})"
                await _persist()
                verdict = await _run_qa(wt, bsha, gates_res)
                gates_failed = any(not g["ok"] for g in gates_res)

                # Automatic 1-round repair loop if QA requests changes or Quality Gates failed
                if verdict == "CHANGES_REQUESTED" or gates_failed:
                    pipe["repair_rounds"] = 1
                    pipe["stage"] = f"Auto-reparación (Slot {builder_slot}) tras QA/Gates"
                    await _persist()
                    qa_notes = self.runtimes[qa_slot].last_message[:4000]
                    await self.dispatch_slot(
                        slot_id=builder_slot,
                        prompt=(
                            "[PIPELINE · AUTO-REPARACIÓN TRAS QA]\n"
                            f"El Auditor QA / Quality Gates detectaron problemas:\n{qa_notes}\n\n"
                            "Corrige todos los hallazgos en este mismo worktree."
                        ),
                        cwd=wt,
                        reuse_existing_worktree=True,
                        resume=bool(self.runtimes[builder_slot].thread_id),
                        allow_failover=False,
                        mission_id=pid,
                        project_id=proj["id"],
                    )
                    await _wait_stage(builder_slot)
                    if gates_cmds:
                        gates_res = await loop.run_in_executor(None, run_quality_gates, Path(wt), gates_cmds)
                        self.runtimes[builder_slot].quality_gates = gates_res
                        pipe["quality_gates"] = gates_res
                    pipe["stage"] = f"Re-auditoría QA (Slot {qa_slot})"
                    await _persist()
                    verdict = await _run_qa(wt, bsha, gates_res)
                    gates_failed = any(not g["ok"] for g in gates_res)

                pipe["qa_verdict"] = verdict
                pipe["summary"] = (self.runtimes[qa_slot].last_message or "")[:260]
                if verdict == "APPROVED" and not gates_failed:
                    pipe["status"] = "done"
                    pipe["stage"] = "Aprobado por QA"
                    send_desktop_notify(f"Pipeline APROBADO · {title}", pipe["summary"])
                else:
                    pipe["status"] = "error" if gates_failed else "stopped"
                    pipe["stage"] = f"Requiere revisión humana (QA: {verdict})"
                    send_desktop_notify(
                        f"Pipeline requiere revisión · {title}",
                        f"Veredicto QA: {verdict}",
                        urgency="critical",
                    )
            except Exception as exc:  # noqa: BLE001 - finalize failed runs even for unexpected provider errors
                pipe["status"] = "error"
                pipe["stage"] = f"Error: {exc}"
                send_desktop_notify(f"Pipeline con error · {title}", str(exc), urgency="critical")
            finally:
                pipe["finished_at"] = time.time()
                await _persist()

        asyncio.create_task(_exec())
        return pipe


def parse_codex_jsonl(raw: str) -> tuple[dict[str, Any], dict[str, Any]]:
    now = time.time()
    meta: dict[str, Any] = {}
    try:
        obj = json.loads(raw)
    except ValueError:
        return {"ts": now, "kind": "stdout", "text": raw}, meta

    ev_type = str(obj.get("type", "event"))
    if isinstance(obj.get("model"), str):
        meta["model"] = obj["model"]
    if isinstance(obj.get("thread_id"), str):
        meta["thread_id"] = obj["thread_id"]
    item = obj.get("item") if isinstance(obj.get("item"), dict) else None

    if item:
        itype = item.get("type", "")
        if itype in ("agent_message", "message"):
            text = item.get("text") or ""
            if not text and isinstance(item.get("content"), list):
                text = "\n".join(c.get("text", "") for c in item["content"] if isinstance(c, dict))
            return {"ts": now, "kind": "assistant", "text": text or raw}, meta
        if itype == "reasoning":
            return {"ts": now, "kind": "reasoning", "text": item.get("text", "")}, meta
        if itype in ("command_execution", "tool_call"):
            cmd = item.get("command") or item.get("name") or itype
            status = item.get("status", "")
            return {"ts": now, "kind": "tool", "text": f"{cmd} [{status}]".strip()}, meta
        if itype == "file_change":
            changes = item.get("changes") or []
            paths = ", ".join(c.get("path", "") for c in changes if isinstance(c, dict))
            return {"ts": now, "kind": "file", "text": f"Archivos: {paths or 'actualizados'}"}, meta

    if ev_type == "error":
        return {"ts": now, "kind": "stderr", "text": obj.get("message") or raw}, meta
    if ev_type == "turn.completed":
        usage = obj.get("usage") or {}
        in_tok = int(usage.get("input_tokens", 0))
        out_tok = int(usage.get("output_tokens", 0))
        meta["usage"] = {"input_tokens": in_tok, "output_tokens": out_tok}
        return {"ts": now, "kind": "system", "text": f"Uso acumulado de conversación (in:{in_tok} · out:{out_tok} tokens)"}, meta
    return {"ts": now, "kind": "event", "text": ev_type}, meta


def read_eter_theme() -> dict[str, str]:
    if ETER_THEME_FILE.exists():
        try:
            return json.loads(ETER_THEME_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {"name": "evernight", "c1": "#c08cf2", "c2": "#8ea3ff", "c3": "#ff75ac", "border": "#c8b6ff"}


hub = SwarmHub()
fairy_ops = fairy_control.Control(hub,CONFIG_ROOT,CODEX_BIN,profile_dir,read_slot_quota,is_recipe_worker_busy)
rounds = fairy_rounds.Rounds(fairy_ops, Path.home() / "proyectos/fairy-mando")


async def clean_temporary_attachments():
    while True:
        try:
            await asyncio.to_thread(db.cleanup_attachments, time.time())
        except (sqlite3.Error, OSError, ValueError):
            hierarchy.log.exception("Could not clean expired attachments")
        await asyncio.sleep(300)


async def refresh_dashboard_quotas():
    # Ephemeral turns do not update the historic session files.
    while True:
        try:
            if hub.clients or not fairy_ops.last:
                await fairy_ops.refresh()
                if (chat_access._last_status or {}).get("connected"):
                    await chat_access.claude_quota.refresh(chat_access._run)
                if hub.clients:
                    await hub.broadcast({"type": "state", "state": hub.snapshot()})
        except Exception:  # noqa: BLE001 - preserve periodic refresh after a failed update
            hierarchy.log.warning("No se pudieron actualizar las cuotas.")
        await asyncio.sleep(120)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # A second local server must never mark a live server's jobs as interrupted.
    with db.DB_PATH.with_suffix(".server.lock").open("a") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db.recover_interrupted()
        chat_dir = Path.home() / ".config" / "eter-swarm"
        if db.DB_PATH == chat_dir / "swarm.db":
            backups = sorted(chat_dir.glob("respaldo-*/swarm.db"),
                             key=lambda path: path.stat().st_mtime, reverse=True)
            for backup in backups:
                try:
                    await asyncio.to_thread(chat_recovery.recover_backups, [backup])
                except (OSError, sqlite3.Error):
                    hierarchy.log.exception("No se pudo recuperar el respaldo %s", backup.parent.name)
        budget = float(hub.config.get("opencode_go_monthly_usd") or 60.0)
        await asyncio.to_thread(opencode_ops.read_opencode_go_usage, monthly_budget_usd=budget)

        # Legacy autonomous queues cannot grant human approval.
        hub.coordinator.recover()
        auth = asyncio.create_task(hub.refresh_auth())
        quotas = asyncio.create_task(refresh_dashboard_quotas())
        cleanup = asyncio.create_task(clean_temporary_attachments())
        reminders = asyncio.create_task(odyssey_api.clock(hub))
        routines = asyncio.create_task(minion_routines.clock(hub))
        try:
            yield
        finally:
            await hub.close_remote()
            auth.cancel()
            cleanup.cancel()
            quotas.cancel()
            reminders.cancel()
            routines.cancel()
            await asyncio.gather(auth, cleanup, quotas, reminders, routines, return_exceptions=True)
            try:
                await hub.coordinator.shutdown()
            finally:
                hub.previews.stop_all()


app = FastAPI(title=".eter Swarm · IA Leader", lifespan=lifespan)



agent_registry.register(app, hub, save_config, CONFIG_ROOT, profile_dir, CODEX_BIN, check_slot_auth, is_recipe_worker_busy)
odyssey_api.register(app, hub)


# Keep a clear failure for outdated clients rather than running unreviewed actions.
@app.post("/api/dispatch", include_in_schema=False)
@app.post("/api/slots/{slot_id}/dispatch", include_in_schema=False)
@app.post("/api/slots/{slot_id}/diff-feedback", include_in_schema=False)
@app.post("/api/missions", include_in_schema=False)
@app.post("/api/pipeline", include_in_schema=False)
@app.post("/api/kanban/run-ready", include_in_schema=False)
@app.post("/api/kanban/{task_id}/launch", include_in_schema=False)
@app.post("/api/supervisor/reply", include_in_schema=False)
async def legacy_dispatch_disabled():
    raise HTTPException(409, "Solicita el plan al IA Leader en el chat y aprueba su versión vigente.")


@app.middleware("http")
async def _no_stale_static_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/assets/"):
        # Large local fonts and backgrounds have Starlette ETags for revalidation.
        response.headers["Cache-Control"] = "private, max-age=3600"
    elif request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class SlotUpdateReq(BaseModel):
    name: str | None = None
    handle: str | None = None
    role: str | None = None
    specialty: str | None = None
    model: str | None = None
    effort: str | None = None
    sandbox: str | None = None
    accent: str | None = None
    reserved: bool | None = None


class BrandingReq(BaseModel):
    app_name: str | None = None
    app_subtitle: str | None = None
    user_name: str | None = None
    supervisor_name: str | None = None
    supervisor_handle: str | None = None


class ApplyPatchReq(BaseModel):
    commit_message: str | None = None


class KanbanCreateReq(BaseModel):
    title: str = Field(..., min_length=1)
    prompt: str = Field(..., min_length=1)
    slot_id: int = 1
    depends_on: str = ""
    cwd: str | None = None
    use_worktree: bool = True


class KanbanPatchReq(BaseModel):
    column_name: str | None = None
    slot_id: int | None = None
    depends_on: str | None = None
    title: str | None = None
    prompt: str | None = None


class ProjectCreateReq(BaseModel):
    name: str = Field(..., min_length=1)
    cwd: str = Field(..., min_length=1)
    quality_gates: list[str] = Field(default_factory=list)
    inject_context: bool = True
    create_dir: bool = True


class ProjectPatchReq(BaseModel):
    name: str | None = None
    cwd: str | None = None
    quality_gates: list[str] | None = None
    inject_context: bool | None = None


class DocWriteReq(BaseModel):
    doc_name: str = Field(..., min_length=1)
    content: str


AttachmentKey = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class ChatReq(BaseModel):
    chat_model: str | None = Field(default=None, min_length=1, max_length=160)
    chat_effort: str | None = Field(default=None, min_length=1, max_length=40)
    agent_id: agent_registry.AgentId | None = None
    model_config = {"extra": "forbid", "strict": True}
    project_id: str | None = None
    message: str = Field(..., min_length=1, max_length=100000)
    action: Literal["message", "approve"] = "message"
    mode: Literal["chat", "agent"] = "agent"
    thread_id: str = "main"
    plan_id: str | None = None
    revision: int | None = Field(default=None, ge=1)
    allow_write: bool = False
    allow_network: bool = False
    allow_admin: bool = False
    images: list[str] = Field(default_factory=list, max_length=8)
    attachment_ids: list[AttachmentKey] = Field(default_factory=list, max_length=attachments.MAX_FILES)
    send_key: AttachmentKey | None = None


class CancelReq(BaseModel):
    project_id: str


class GeminiKeyReq(BaseModel):
    api_key: str = ""
    model: str = "gemini-2.5-flash"


class KnowledgeCreateReq(BaseModel):
    topic: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    sources: list[dict[str, str]] = Field(default_factory=list)
    tags: str = "manual"
    origin: str = "user-pin"


class KnowledgeLearnReq(BaseModel):
    topic: str = Field(..., min_length=2)


class PinDecisionReq(BaseModel):
    title: str = "Decisión de Chat"
    content: str = Field(..., min_length=1)


class PreviewStartReq(BaseModel):
    command: str | None = None


class CustomThemeReq(BaseModel):
    overrides: dict[str, str] = Field(default_factory=dict)


class SettingsReq(BaseModel):
    theme: str | None = None
    default_cwd: str | None = None
    quality_gates: list[str] | None = None
    opencode_go_monthly_usd: float | None = None


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/projects")
async def api_projects_list() -> dict[str, Any]:
    return {"active": hub.active_project(), "projects": db.list_projects()}


@app.get("/api/fs/list")
async def api_fs_list(path: str = "", show_hidden: bool = False) -> dict[str, Any]:
    """Read-only folder browser for picking any project directory."""
    home = Path.home()
    raw = (path or "").strip()
    target = Path(raw).expanduser() if raw else home
    try:
        target = target.resolve()
    except OSError:
        target = home
    if not target.exists() or not target.is_dir():
        target = target.parent if target.parent.exists() and target.parent.is_dir() else home

    dirs: list[dict[str, str]] = []
    try:
        entries = sorted(target.iterdir(), key=lambda p: p.name.lower())
        for p in entries:
            if not p.is_dir():
                continue
            if not show_hidden and p.name.startswith("."):
                continue
            dirs.append({"name": p.name, "path": str(p)})
            if len(dirs) >= 120:
                break
    except PermissionError:
        pass

    shortcuts = [
        {"label": "Esta app (Swarm)", "path": str(APP_DIR)},
        {"label": "Home (~)", "path": str(home)},
        {"label": "Proyectos", "path": str(home / "proyectos")},
        {"label": "Documents", "path": str(home / "Documents")},
    ]
    return {
        "current": str(target),
        "parent": str(target.parent) if target.parent != target else "",
        "dirs": dirs,
        "shortcuts": shortcuts,
    }


@app.post("/api/projects")
async def api_projects_create(req: ProjectCreateReq) -> dict[str, Any]:
    target_path = Path(req.cwd.strip()).expanduser()
    if target_path.exists() and not target_path.is_dir():
        raise HTTPException(status_code=400, detail="La ruta indicada es un archivo, no una carpeta")
    if not target_path.exists() and req.create_dir:
        try:
            target_path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise HTTPException(status_code=400, detail=f"No se pudo crear la carpeta: {exc}") from exc

    slug = re.sub(r"[^a-z0-9-]+", "-", req.name.strip().lower()).strip("-") or uuid.uuid4().hex[:6]
    if db.get_project(slug):
        slug = f"{slug}-{uuid.uuid4().hex[:4]}"
    proj = db.upsert_project(
        {
            "id": slug,
            "name": req.name.strip(),
            "cwd": str(target_path),
            "quality_gates": [g.strip() for g in req.quality_gates if g.strip()],
            "inject_context": req.inject_context,
        }
    )
    hub.config["active_project_id"] = proj["id"]
    hub.config["default_cwd"] = proj["cwd"]
    hub.config["quality_gates"] = proj["quality_gates"]
    save_config(hub.config)
    docs_ops.project_docs_dir(proj["id"])
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return proj


@app.post("/api/projects/{project_id}/select")
async def api_projects_select(project_id: str) -> dict[str, Any]:
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")
    hub.config["active_project_id"] = proj["id"]
    hub.config["default_cwd"] = proj["cwd"]
    hub.config["quality_gates"] = proj["quality_gates"]
    save_config(hub.config)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "active": proj}


@app.patch("/api/projects/{project_id}")
async def api_projects_patch(project_id: str, req: ProjectPatchReq) -> dict[str, Any]:
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")
    if req.name is not None:
        proj["name"] = req.name.strip()
    if req.cwd is not None and hub.coordinator.active(project_id) and req.cwd != proj["cwd"]:
        raise HTTPException(409, "No cambies de carpeta durante una misión.")
    if req.cwd is not None:
        proj["cwd"] = str(Path(req.cwd).expanduser())
    if req.quality_gates is not None:
        proj["quality_gates"] = [g.strip() for g in req.quality_gates if g.strip()]
    if req.inject_context is not None:
        proj["inject_context"] = req.inject_context
    updated = db.upsert_project(proj)
    if hub.config.get("active_project_id") == project_id:
        hub.config["default_cwd"] = updated["cwd"]
        hub.config["quality_gates"] = updated["quality_gates"]
        save_config(hub.config)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return updated


@app.delete("/api/projects/{project_id}")
async def api_projects_delete(project_id: str) -> dict[str, Any]:
    if project_id == db.DEFAULT_PROJECT_ID:
        raise HTTPException(status_code=400, detail="No se puede borrar el proyecto base")
    if hub.coordinator.active(project_id):
        raise HTTPException(409, "Cancela la misión antes de borrar el proyecto.")
    hub.coordinator.flows.pop(project_id, None)
    db.delete_project(project_id)
    if hub.config.get("active_project_id") == project_id:
        hub.config["active_project_id"] = db.DEFAULT_PROJECT_ID
        save_config(hub.config)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True}


@app.get("/api/docs")
async def api_docs_read() -> dict[str, Any]:
    proj = hub.active_project()
    return {"project_id": proj["id"], "inject_context": proj["inject_context"], "docs": docs_ops.read_all_docs(proj["id"])}


@app.post("/api/docs")
async def api_docs_write(req: DocWriteReq) -> dict[str, Any]:
    proj = hub.active_project()
    try:
        res = docs_ops.write_doc(proj["id"], req.doc_name, req.content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return res


@app.post("/api/theme/custom")
async def api_custom_theme(req: CustomThemeReq) -> dict[str, Any]:
    allowed = {"accent", "accent2", "bgCanvas", "radiusPanel", "scrimOpacity"}
    cleaned = {k: str(v).strip() for k, v in (req.overrides or {}).items() if k in allowed and str(v).strip()}
    hub.config["custom_theme"] = cleaned
    save_config(hub.config)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "custom_theme": cleaned}


MENTION_RE = re.compile(r"@([a-zA-Z0-9_-]+)")


def parse_chat_mentions(
    message: str,
    slots_cfg: list[dict[str, Any]],
    branding: dict[str, Any] | None = None,
) -> list[int]:
    """Parse @mentions in a Chat Estudio message into ordered unique slot IDs (0=Supervisor, 1..7=Units)."""
    aliases: dict[str, list[int]] = {
        "antigravity": [0],
        "supervisor": [0],
        "agy": [0],
        "unit0": [0],
        "unit00": [0],
        "unit-00": [0],
        "astra": [1],
        "arquitecto": [1],
        "unit1": [1],
        "unit01": [1],
        "unit-01": [1],
        "hoshimi": [2],
        "ui": [2],
        "unit2": [2],
        "unit02": [2],
        "unit-02": [2],
        "silver": [3],
        "sol": [3],
        "backend": [3],
        "unit3": [3],
        "unit03": [3],
        "unit-03": [3],
        "stelle": [4],
        "qa": [4],
        "unit4": [4],
        "unit04": [4],
        "unit-04": [4],
        "blade": [5],
        "batch": [5],
        "unit5": [5],
        "unit05": [5],
        "unit-05": [5],
        "fairy": [6],
        "local": [6],
        "ollama": [6],
        "unit6": [6],
        "unit06": [6],
        "unit-06": [6],
        "opencode": [7],
        "go": [7],
        "unit7": [7],
        "unit07": [7],
        "unit-07": [7],
    }
    if branding:
        sup_h = re.sub(r"[^a-z0-9_-]+", "", (branding.get("supervisor_handle") or "").lower().lstrip("@"))
        if sup_h:
            aliases[sup_h] = [0]
        sup_first = re.sub(r"[^a-z0-9_-]+", "", (branding.get("supervisor_name") or "").split()[0].lower()) if branding.get("supervisor_name") else ""
        if sup_first:
            aliases[sup_first] = [0]

    # Dynamic aliases from custom handles & slot names in config
    active_council = [0]
    for s in slots_cfg:
        sid = int(s["id"])
        custom_h = re.sub(r"[^a-z0-9_-]+", "", (s.get("handle") or "").lower().lstrip("@"))
        if custom_h:
            aliases[custom_h] = [sid]
        first = re.sub(r"[^a-z0-9_-]+", "", (s.get("name") or "").split()[0].lower()) if s.get("name") else ""
        if first and first not in aliases:
            aliases[first] = [sid]
        if not s.get("reserved") and sid in (1, 3, 4, 6, 7):
            active_council.append(sid)
    aliases["todos"] = active_council
    aliases["all"] = active_council
    aliases["consejo"] = active_council
    aliases["debate"] = active_council

    found: list[int] = []
    for raw_tag in MENTION_RE.findall(message or ""):
        key = raw_tag.lower()
        for sid in aliases.get(key, []):
            if sid not in found:
                found.append(sid)
    return found


@app.get("/api/chat/{message_id}/content")
async def api_chat_content(message_id: str, project_id: str) -> dict[str, str]:
    if project_id not in (chat_access.GENERAL,hub.active_project()["id"]):
        raise HTTPException(409, "El proyecto activo cambió")
    content = db.chat_content(project_id, message_id)
    if content is None:
        raise HTTPException(404, "Mensaje no disponible")
    return {"content": content}


ATTACHMENT_COOKIE = "swarm_attachment_session"


def attachment_owner(request: Request | None):
    token = request.cookies.get(ATTACHMENT_COOKIE, "") if request else ""
    if re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        owner = hashlib.sha256(token.encode()).hexdigest()
        if db.has_attachment_session(owner):
            return owner
    raise HTTPException(401, "Abre una sesión del compositor para usar adjuntos.")


remote_service.register(app, hub, save_config, attachment_owner)
mobile_approval.register(app, attachment_owner)
chat_access.register(app, attachment_owner)


@app.get("/api/chat/models/{sid}")
async def chat_models(sid: int):
    return {"models": await chat_access.model_options(hub, sid)}
studio_skills.register(app, hub, attachment_owner)


@app.get("/api/chat/studio/references/{code}")
async def reference_sample(code: str, small: bool = False):
    image = await studio_references.sample(code, small)
    if not image:
        raise HTTPException(404, "No se pudo cargar esta referencia.")
    return Response(image, media_type="image/jpeg", headers={
        "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'inline; filename="Referencia-{code}.jpg"',
    })


@app.post("/api/chat/attachment-session")
async def api_attachment_session(request: Request, response: Response):
    origin = request.headers.get("origin")
    if (request.headers.get("x-swarm-session") != "studio"
            or (origin and origin != f"{request.url.scheme}://{request.url.netloc}")):
        raise HTTPException(403, "Origen de sesión inválido.")
    try:
        attachment_owner(request)
    except HTTPException:
        token = secrets.token_urlsafe(32)
        db.add_attachment_session(hashlib.sha256(token.encode()).hexdigest())
        response.set_cookie(ATTACHMENT_COOKIE, token, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", max_age=30 * attachments.TTL)
    response.headers["Cache-Control"] = "no-store"
    return attachments.policy()


@app.put("/api/chat/attachments/{upload_key}")
async def api_put_attachment(upload_key: AttachmentKey, project_id: str, request: Request):
    owner = attachment_owner(request)
    if project_id not in (chat_access.GENERAL,hub.active_project()["id"]):
        raise HTTPException(409, "El proyecto activo cambió.")
    name = attachments.filename(unquote(request.headers.get("x-file-name", "")))
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > attachments.MAX_BYTES:
            raise HTTPException(413, "El archivo supera los 12 MB.")
        body.extend(chunk)
    data = bytes(body)
    mime = await asyncio.to_thread(attachments.media_type, name, data)
    try:
        return db.store_attachment(file_id=uuid.uuid4().hex, project_id=project_id, owner=owner,
                                   upload_key=upload_key, name=name, media_type=mime, content=data,
                                   ttl=attachments.TTL, quota=3 * attachments.MAX_FILES)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(409, str(exc)) from exc


@app.delete("/api/chat/attachments/{upload_key}")
async def api_discard_attachment(upload_key: AttachmentKey, project_id: str, request: Request):
    db.discard_attachment(project_id, attachment_owner(request), upload_key)
    return {"ok": True}


def attachment_response(file):
    return Response(file["content"], media_type=file["media_type"], headers={
        "Content-Security-Policy": "sandbox; default-src 'none'",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(file["name"], safe=""),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })


async def chat_preview(file_id, owner, small, general=False):
    try:
        image = await chat_media.preview(chat_access.GENERAL if general else hub.active_project()["id"], file_id, owner, small)
    except ValueError as exc:
        raise HTTPException(415, "No se puede mostrar esta imagen.") from exc
    if image is None:
        raise HTTPException(404, "Imagen no disponible en esta conversación.")
    return Response(image, media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Cross-Origin-Resource-Policy": "same-origin",
    })


@app.get("/api/chat/attachments/{file_id}/preview")
async def api_attachment_preview(file_id: AttachmentKey, request: Request, small: bool = False, general: bool=False):
    return await chat_preview(file_id, attachment_owner(request), small, general)


@app.get("/api/chat/deliveries/{file_id}/preview")
async def api_delivery_preview(file_id: AttachmentKey, small: bool = False, general: bool=False):
    return await chat_preview(file_id, None, small, general)


@app.get("/api/chat/deliveries/{file_id}/file")
async def api_chat_delivery(file_id: AttachmentKey, general: bool=False):
    pid = chat_access.GENERAL if general else hub.active_project()["id"]
    file = await asyncio.to_thread(db.read_delivery, pid, file_id)
    if file is None:
        raise HTTPException(404, "Archivo no disponible en esta conversación.")
    # Never render worker-supplied HTML or SVG on the Swarm origin.
    return attachment_response({**file, "media_type": "application/octet-stream"})


@app.get("/api/chat/attachments/{file_id}/file")
async def api_chat_attachment_file(file_id: AttachmentKey, request: Request, general: bool=False):
    file = db.read_attachment(file_id, owner=attachment_owner(request))
    if file is None:
        raise HTTPException(404, "Adjunto no disponible.")
    return attachment_response(file)


@app.get("/api/missions/{mission_id}/attachments/{file_id}")
async def api_mission_attachment(mission_id: str, file_id: AttachmentKey, request: Request):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Se requiere una credencial de unidad.")
    return attachment_response(hub.coordinator.download_attachment(token, mission_id, file_id))


async def _capture_pc_screenshot() -> tuple[str, bytes]:
    grim = shutil.which("grim")
    if not grim:
        raise HTTPException(503, "grim no está instalado para capturar la pantalla.")
    proc = await asyncio.create_subprocess_exec(
        grim, "-t", "png", "-",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=8)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise HTTPException(504, "Tiempo agotado al capturar la pantalla.") from None
    if proc.returncode != 0 or not out:
        detail = (err or b"").decode(errors="ignore").strip()[:160] or "Error al ejecutar grim."
        raise HTTPException(503, f"No pude capturar la pantalla: {detail}")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"captura-pc-{stamp}.png", out


@app.post("/api/chat")
async def api_chat_send(req: ChatReq, request: Request = None) -> dict[str, Any]:
    project = hub.active_project()
    if req.project_id == chat_access.GENERAL or (req.project_id is None and req.mode=="chat"):
        if req.mode!="chat":
            raise HTTPException(422,"El chat general no admite misiones.")
        project=chat_access.scope()
        req=req.model_copy(update={"project_id":chat_access.GENERAL})
    if req.project_id != project["id"]:
        raise HTTPException(409, "El proyecto activo cambió. Revisa el borrador.")
    if req.thread_id != odyssey_store.active(project["id"]):
        raise HTTPException(409, "El hilo activo cambió. Revisa el borrador.")
    if req.images:
        raise HTTPException(422, "Vuelve a seleccionar las imágenes en el compositor.")
    if req.action == "message" and req.message.strip().lower() in ("/captura", "/screenshot"):
        name, png = await _capture_pc_screenshot()
        pid, tid = project["id"], req.thread_id
        user_msg = db.add_chat_message({
            "id": uuid.uuid4().hex, "project_id": pid, "thread_id": tid,
            "role": "user", "model": "", "slot_id": None,
            "cognitive_mode": "CHAT", "content": req.message.strip(), "images": [], "sources": [],
        })
        reply_msg = db.add_chat_message({
            "id": uuid.uuid4().hex, "project_id": pid, "thread_id": tid,
            "role": "leader", "model": "Captura PC", "slot_id": None,
            "cognitive_mode": "CHAT", "content": f"Captura actual del escritorio (`{name}`).", "images": [], "sources": [],
        }, deliveries=[{"name": name, "media_type": "image/png", "content": png}])
        await hub.broadcast({"type": "chat", "message": user_msg})
        await hub.broadcast({"type": "chat", "message": reply_msg})
        await hub.broadcast({"type": "state", "state": hub.snapshot()})
        return {"ok": True, "captured": True, "file": name}
    if req.attachment_ids or req.send_key:
        return await hub.coordinator.submit(project, req, owner=attachment_owner(request))
    return await hub.coordinator.submit(project, req)


class MissionActionReq(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    project_id: str
    thread_id: str
    plan_id: str
    revision: int = Field(ge=1)


@app.post("/api/orchestration/resume")
async def resume_mission(req: MissionActionReq, request: Request):
    attachment_owner(request)
    project = hub.active_project()
    if req.project_id != project["id"]:
        raise HTTPException(409,"El proyecto activo cambió.")
    return await hub.coordinator.resume(project,req.thread_id,req.plan_id,req.revision)


@app.post("/api/orchestration/rollback")
async def rollback_mission(req: MissionActionReq, request: Request):
    attachment_owner(request)
    project = hub.active_project()
    if req.project_id != project["id"] or any(rt.status=="running" for rt in hub.runtimes.values()):
        raise HTTPException(409,"Comprueba el proyecto activo y espera a que terminen las tareas.")
    return await hub.coordinator.rollback(project,req.thread_id,req.plan_id,req.revision)


@app.post("/api/orchestration/cancel")
async def api_cancel_plan(req: CancelReq):
    if req.project_id not in (chat_access.GENERAL,hub.active_project()["id"]):
        raise HTTPException(409, "El proyecto activo cambió.")
    return await hub.coordinator.cancel(req.project_id)


@app.get("/api/supervisor/inbox")
async def api_supervisor_inbox(pending: bool = False) -> dict[str, Any]:
    return {"inbox": db.list_supervisor_inbox(30, only_pending=pending)}


@app.get("/api/supervisor/wait")
async def api_supervisor_wait(timeout: float = 3600.0) -> dict[str, Any]:
    """Zero-CPU event-driven long-poll for UNIT-00 Antigravity live daemon mode.

    Blocks on an asyncio.Event (0.0% CPU) until a @antigravity mention arrives, then
    returns the pending inbox items + recent multi-agent debate transcript immediately.
    """
    hub.supervisor_listeners += 1
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    try:
        pending = db.list_supervisor_inbox(10, only_pending=True)
        if not pending:
            hub.supervisor_event.clear()
            try:
                if timeout > 0:
                    await asyncio.wait_for(hub.supervisor_event.wait(), timeout=timeout)
                else:
                    await hub.supervisor_event.wait()
            except TimeoutError:
                return {"ok": True, "timeout": True, "pending": []}
            pending = db.list_supervisor_inbox(10, only_pending=True)

        proj = db.get_project(pending[0]["project_id"]) if pending else hub.active_project()
        proj = proj or hub.active_project()
        recent_chat = db.list_chat_messages(proj["id"], 16)[-12:]
        return {
            "ok": True,
            "timeout": False,
            "project": proj,
            "pending": pending,
            "recent_chat": [
                {
                    "role": m["role"],
                    "slot_id": m.get("slot_id"),
                    "model": m.get("model"),
                    "content": (m.get("content") or "")[:900],
                }
                for m in recent_chat
            ],
        }
    finally:
        hub.supervisor_listeners = max(0, hub.supervisor_listeners - 1)
        await hub.broadcast({"type": "state", "state": hub.snapshot()})


@app.post("/api/supervisor/gemini-key")
async def api_supervisor_gemini_key(req: GeminiKeyReq) -> dict[str, Any]:
    hub.config["gemini_api_key"] = req.api_key.strip()
    hub.config["gemini_model"] = req.model.strip() or "gemini-2.5-flash"
    save_config(hub.config)
    try:
        os.chmod(CONFIG_FILE, 0o600)
    except OSError:
        pass
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "configured": bool(hub.config["gemini_api_key"]), "model": hub.config["gemini_model"]}


@app.get("/api/knowledge")
async def api_knowledge_list() -> dict[str, Any]:
    return {"entries": db.list_knowledge_entries(60)}


@app.post("/api/knowledge")
async def api_knowledge_add(req: KnowledgeCreateReq) -> dict[str, Any]:
    entry = hub.save_consolidated_knowledge(
        topic=req.topic,
        summary=req.summary,
        sources=req.sources,
        tags=req.tags,
        origin=req.origin,
    )
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "entry": entry}


@app.post("/api/knowledge/learn")
async def api_knowledge_learn(req: KnowledgeLearnReq) -> dict[str, Any]:
    """One-click web research + synthesize + persist into Fairy's knowledge base."""
    topic = req.topic.strip()
    loop = asyncio.get_running_loop()
    web_ctx = await loop.run_in_executor(None, web_ops.gather_web_context, topic, "always", 5)
    sources = web_ctx.get("sources") or []
    if not sources:
        raise HTTPException(status_code=502, detail="No se encontraron fuentes web para ese tema.")

    grounding = web_ops.format_fairy_grounding([], sources)
    summary_text = ""
    if any(s.get("provider") == "ollama" for s in hub.config["slots"]) and not ollama_ops.is_game_mode_active():
        models = ollama_ops.list_local_models()
        if models:
            model_name = models[0]["slug"]
            def _synth() -> str:
                buf = []
                for piece, _ in ollama_ops.stream_ollama_chat(
                    model=model_name,
                    prompt=(
                        f"Sintetiza en español (4-6 viñetas concretas, con datos, versiones y fechas reales) "
                        f"lo más importante y actualizado sobre: {topic}. Cita fuentes como [1], [2]."
                    ),
                    system_prompt=f"Eres Fairy Local actualizando tu base de conocimiento.\n\n{grounding}",
                ):
                    if piece:
                        buf.append(piece)
                return "".join(buf).strip()
            try:
                summary_text = await loop.run_in_executor(None, _synth)
            except Exception:  # noqa: BLE001 - keep the partial synthesis when a provider fails
                summary_text = ""
    if not summary_text:
        summary_text = "\n".join(f"- **{s['title']}**: {s['snippet']} ({s['url']})" for s in sources[:4])

    entry = hub.save_consolidated_knowledge(
        topic=topic[:120],
        summary=summary_text[:1500],
        sources=sources[:6],
        tags="web,learn,fairy",
        origin="learn-web",
    )
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "entry": entry}


@app.delete("/api/knowledge/{entry_id}")
async def api_knowledge_delete(entry_id: str) -> dict[str, Any]:
    db.delete_knowledge_entry(entry_id)
    web_ops.sync_knowledge_markdown(db.list_knowledge_entries(80), docs_ops.KNOWLEDGE_FILE)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True}


class LibraryUploadReq(BaseModel):
    filename: str = Field(..., min_length=1)
    data_url: str = Field(..., min_length=1)


@app.get("/api/library")
async def api_library_list() -> dict[str, Any]:
    return {"docs": db.list_library_docs()}


@app.post("/api/library/upload")
async def api_library_upload(req: LibraryUploadReq) -> dict[str, Any]:
    ensure_dirs()
    raw_name = Path(req.filename).name
    safe_name = re.sub(r"[^a-zA-Z0-9._ -]+", "_", raw_name).strip() or "documento.pdf"
    ext = Path(safe_name).suffix.lower()
    if ext != ".pdf" and ext not in pdf_ops.TEXT_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Formato no soportado ({ext}). Usa PDF, Markdown (.md) o TXT.")

    b64_part = req.data_url.split(",", 1)[1] if "," in req.data_url else req.data_url
    try:
        raw_bytes = base64.b64decode(b64_part)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Contenido base64 inválido") from exc
    if len(raw_bytes) > 25 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Archivo demasiado grande (máximo 25 MB)")

    doc_id = f"doc-{uuid.uuid4().hex[:10]}"
    dest = LIBRARY_DIR / f"{doc_id}_{safe_name}"
    dest.write_bytes(raw_bytes)

    try:
        pages = await asyncio.get_running_loop().run_in_executor(None, pdf_ops.extract_pages, dest)
        chunks = pdf_ops.chunk_pages(pages)
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not chunks:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="No se pudo extraer texto legible del documento (si es PDF escaneado, necesita OCR).")

    rec = db.add_library_doc(
        {
            "id": doc_id,
            "name": safe_name,
            "file_path": str(dest),
            "pages": len(pages),
            "size_bytes": len(raw_bytes),
        },
        chunks,
    )
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "doc": rec}


@app.delete("/api/library/{doc_id}")
async def api_library_delete(doc_id: str) -> dict[str, Any]:
    removed = db.delete_library_doc(doc_id)
    if removed and removed.get("file_path"):
        try:
            Path(removed["file_path"]).unlink(missing_ok=True)
        except OSError:
            pass
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True}


@app.get("/api/library/search")
async def api_library_search(q: str = "", limit: int = 5) -> dict[str, Any]:
    return {"hits": db.search_library_chunks(q, limit=min(max(1, limit), 15))}


@app.post("/api/chat/pin-decision")
async def api_chat_pin_decision(req: PinDecisionReq) -> dict[str, Any]:
    proj = hub.active_project()
    docs = docs_ops.read_all_docs(proj["id"])
    cur = (docs.get("DECISIONS.md") or "").rstrip()
    ts = time.strftime("%Y-%m-%d %H:%M")
    entry = f"\n\n## {ts} · {req.title.strip()}\n{req.content.strip()}\n"
    res = docs_ops.write_doc(proj["id"], "DECISIONS.md", cur + entry)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return res


@app.delete("/api/chat")
async def api_chat_clear(project_id: str | None = None, thread_id: str = "main") -> dict[str, Any]:
    proj = chat_access.scope() if project_id==chat_access.GENERAL else hub.active_project()
    if project_id not in (None,proj["id"]) or thread_id != odyssey_store.active(proj["id"]):
        raise HTTPException(409, "El hilo activo cambió.")
    current = await odyssey_api.select_thread(hub, proj["id"], "new",
        agent_id=odyssey_store.thread_agent(proj["id"], thread_id))
    return {"ok": True, "active": current}


@app.post("/api/slots/{slot_id}/preview/start")
async def api_preview_start(slot_id: int, req: PreviewStartReq | None = None) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt:
        raise HTTPException(status_code=404, detail="Slot no existe")
    proj = hub.active_project()
    target = rt.worktree_path if rt.project_id == proj["id"] and rt.worktree_path else proj["cwd"]
    try:
        info = hub.previews.start(slot_id, target, command=req.command if req else None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (RuntimeError, OSError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return info


@app.post("/api/slots/{slot_id}/preview/stop")
async def api_preview_stop(slot_id: int) -> dict[str, Any]:
    info = hub.previews.stop(slot_id)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return info


@app.get("/api/state")
async def api_state() -> dict[str, Any]:
    return hub.snapshot()


@app.get("/api/usage/phases")
async def api_usage_phases(project_id: str | None = None, mission_id: str | None = None):
    import mission_insights
    import usage_meter
    data=await asyncio.to_thread(usage_meter.summary, project_id, mission_id)
    if project_id and not mission_id:
        data["performance"]=await asyncio.to_thread(mission_insights.stats,project_id)
    return data


@app.post("/api/auth/refresh")
async def api_refresh_auth(slot_id: int | None = None) -> dict[str, Any]:
    await hub.refresh_auth(slot_id)
    return {"ok": True, "slots": {k: v.auth for k, v in hub.runtimes.items()}}


@app.post("/api/settings")
async def api_settings(req: SettingsReq) -> dict[str, Any]:
    if req.theme is not None:
        hub.config["theme"] = req.theme
    if req.default_cwd is not None:
        hub.config["default_cwd"] = req.default_cwd
    if req.quality_gates is not None:
        hub.config["quality_gates"] = [g.strip() for g in req.quality_gates if g.strip()]
    if req.opencode_go_monthly_usd is not None:
        hub.config["opencode_go_monthly_usd"] = max(5.0, min(1000.0, float(req.opencode_go_monthly_usd)))
    save_config(hub.config)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "config": hub.config}


@app.get("/api/opencode/usage")
async def api_opencode_usage() -> dict[str, Any]:
    budget = float(hub.config.get("opencode_go_monthly_usd") or 60.0)
    return await asyncio.to_thread(opencode_ops.read_opencode_go_usage, monthly_budget_usd=budget)


@app.post("/api/branding")
async def api_branding(req: BrandingReq) -> dict[str, Any]:
    branding = dict(hub.config.get("branding") or DEFAULT_BRANDING)
    for key in ("app_name", "app_subtitle", "user_name", "supervisor_name", "supervisor_handle"):
        val = getattr(req, key)
        if val is not None and val.strip():
            cleaned = val.strip()[:60]
            if key == "supervisor_handle":
                cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "", cleaned.lstrip("@")).lower() or "antigravity"
            branding[key] = cleaned
    hub.config["branding"] = branding
    save_config(hub.config)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "branding": branding}


@app.get("/api/uploads/{fname}")
async def api_get_upload(fname: str) -> FileResponse:
    target = (UPLOADS_DIR / fname).resolve()
    if (not re.fullmatch(r"img-[0-9]+-[a-f0-9]{6}\.(jpg|png|webp)", fname)
            or target.parent != UPLOADS_DIR.resolve() or not target.is_file()):
        raise HTTPException(status_code=404, detail="Imagen no encontrada")
    return FileResponse(target)


class ClaudeIdentityReq(BaseModel):
    model_config = {"extra": "forbid", "strict": True, "str_strip_whitespace": True}
    name: str = Field(min_length=1, max_length=80)
    handle: str = Field(min_length=1, max_length=65)
    role: str = Field(min_length=1, max_length=140)


@app.patch("/api/branding/claude")
async def update_claude_identity(req: ClaudeIdentityReq) -> dict[str, Any]:
    handle = req.handle.removeprefix("@").lower()
    if not re.fullmatch(r"[a-z0-9_-]{1,64}", handle):
        raise HTTPException(422, "Usa letras sin acentos, números, guion o guion bajo para el alias.")
    if any(handle == slot.get("handle") for slot in hub.config["slots"]) or handle == hub.config.get("branding", {}).get("supervisor_handle"):
        raise HTTPException(409, "Este alias ya está en uso.")
    agent_registry.check_handle(hub, handle, chat_access.CLAUDE)
    identity = {"name": req.name, "handle": handle, "role": req.role}
    save_config({**hub.config, "claude_identity": identity})
    hub.config["claude_identity"] = identity
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "slot": chat_access.claude_identity(hub)}


@app.patch("/api/slots/{slot_id}")
async def api_update_slot(slot_id: int, req: SlotUpdateReq) -> dict[str, Any]:
    scfg = hub.get_slot_cfg(slot_id)
    if req.handle and agent_registry.agents(hub):
        agent_registry.check_handle(hub, re.sub(r"[^a-zA-Z0-9_-]+", "", req.handle), slot_id)
    for field_name in ("name", "handle", "role", "specialty", "model", "effort", "sandbox", "accent", "reserved"):
        val = getattr(req, field_name)
        if val is not None:
            if field_name == "handle":
                val = re.sub(r"[^a-zA-Z0-9_-]+", "", str(val).lstrip("@")).lower() or HANDLE_DEFAULTS.get(slot_id, f"unit{slot_id}")
            scfg[field_name] = val
    save_config(hub.config)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "slot": scfg}


@app.post("/api/slots/{slot_id}/login")
async def api_slot_login(slot_id: int) -> dict[str, Any]:
    scfg = hub.get_slot_cfg(slot_id)
    if scfg.get("provider") == "ollama":
        await hub.refresh_auth(slot_id)
        return {"ok": True, "message": "UNIT-06 usa Ollama local (no requiere login de OpenAI)."}
    if scfg.get("provider") == "opencode":
        await hub.refresh_auth(slot_id)
        return {"ok": True, "message": "UNIT-07 usa tu sesión local de OpenCode Go (~/.local/share/opencode)."}
    pdir = profile_dir(slot_id)
    kitty = shutil.which("kitty")
    if not kitty:
        raise HTTPException(status_code=500, detail="kitty no encontrado; corre: eter-swarm login " + str(slot_id))
    cmd = (
        f'echo "=== Login .eter Swarm · {scfg["code"]} ===";'
        f'echo "CODEX_HOME={pdir}";'
        f'CODEX_HOME="{pdir}" "{CODEX_BIN}" login;'
        f'echo ""; echo "Listo. Cierra esta ventana y pulsa Verificar cuentas."'
    )
    await asyncio.to_thread(subprocess.Popen, [kitty, "--title", f"Swarm Login · {scfg['code']}", "-e", "bash", "-c", cmd])
    return {"ok": True, "message": f"Ventana de login abierta en Kitty para {scfg['code']}"}


@app.post("/api/slots/{slot_id}/quality-gates")
async def api_slot_quality_gates(slot_id: int) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt:
        raise HTTPException(status_code=404, detail="Slot no existe")
    proj = hub.active_project()
    target = Path(rt.worktree_path if rt.project_id == proj["id"] and rt.worktree_path else proj["cwd"])
    cmds = list(hub.config.get("quality_gates") or [])
    if not cmds:
        return {"ok": True, "results": [], "message": "Sin Quality Gates configurados"}
    loop = asyncio.get_running_loop()
    results = await loop.run_in_executor(None, run_quality_gates, target, cmds)
    rt.quality_gates = results
    await hub.broadcast({"type": "slot_update", "slot": rt.to_public()})
    return {"ok": all(r["ok"] for r in results), "results": results}


@app.post("/api/slots/{slot_id}/summarize-diff")
async def api_summarize_diff(slot_id: int) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt:
        raise HTTPException(status_code=404, detail="Slot no existe")
    proj = hub.active_project()
    worktree = rt.worktree_path if rt.project_id == proj["id"] else None
    target = Path(worktree or proj["cwd"])
    if not target or not target.exists():
        return {"summary": "Sin workspace activo.", "commit_message": ""}
    info = await asyncio.to_thread(git_ops.get_full_diff, target, rt.base_sha if worktree else None)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, ollama_ops.summarize_diff_and_commit, info.get("diff", ""))


@app.get("/api/kanban")
async def api_kanban_list() -> dict[str, Any]:
    proj = hub.active_project()
    return {"tasks": db.list_kanban(project_id=proj["id"])}


@app.post("/api/kanban")
async def api_kanban_create(req: KanbanCreateReq) -> dict[str, Any]:
    proj = hub.active_project()
    task = db.upsert_kanban(
        {
            "id": uuid.uuid4().hex[:8],
            "project_id": proj["id"],
            "title": req.title.strip(),
            "prompt": req.prompt.strip(),
            "column_name": "backlog",
            "slot_id": req.slot_id,
            "depends_on": (req.depends_on or "").strip(),
            "cwd": req.cwd or proj["cwd"],
            "use_worktree": 1 if req.use_worktree else 0,
            "run_id": None,
        }
    )
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return task


@app.patch("/api/kanban/{task_id}")
async def api_kanban_patch(task_id: str, req: KanbanPatchReq) -> dict[str, Any]:
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    task = db.update_kanban_fields(task_id, **updates)
    if not task:
        raise HTTPException(status_code=404, detail="Tarea no encontrada")
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return task


@app.delete("/api/kanban/{task_id}")
async def api_kanban_delete(task_id: str) -> dict[str, Any]:
    db.delete_kanban(task_id)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True}


@app.post("/api/slots/{slot_id}/stop")
async def api_stop_slot(slot_id: int) -> dict[str, Any]:
    return await hub.stop_slot(slot_id)


@app.post("/api/stop-all")
async def api_stop_all() -> dict[str, Any]:
    await minion_routines.stop_current(hub)
    for pid in list(hub.coordinator.flows):
        await hub.coordinator.cancel(pid, origin="stop_all")
    return {"ok": True, "results": [await hub.stop_slot(sid) for sid in list(hub.runtimes.keys())]}


@app.get("/api/slots/{slot_id}/diff")
async def api_slot_diff(slot_id: int) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt:
        raise HTTPException(status_code=404, detail="Slot no existe")
    proj = hub.active_project()
    worktree = rt.worktree_path if rt.project_id == proj["id"] else None
    target = Path(worktree or proj["cwd"])
    if not target or not target.exists():
        return {"status": "", "diff": "", "files": 0, "worktree": False, "apply_check": {"can_apply": True, "detail": ""}}
    info = await asyncio.to_thread(git_ops.get_full_diff, target, rt.base_sha if worktree else None)
    info["worktree"] = bool(worktree)
    info["branch"] = rt.worktree_branch if worktree else None
    info["quality_gates"] = rt.quality_gates if rt.project_id == proj["id"] else []
    if info.get("preview_only"):
        info["apply_check"] = {"can_apply": False, "detail": "Vista previa con caracteres no UTF-8."}
    elif worktree and rt.repo_root and info.get("diff"):
        info["apply_check"] = git_ops.check_apply_patch(Path(rt.repo_root), info["diff"])
    else:
        info["apply_check"] = {"can_apply": True, "detail": "Sin cambios"}
    return info


@app.post("/api/slots/{slot_id}/worktree/apply")
async def api_apply_worktree(slot_id: int, req: ApplyPatchReq | None = None) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if rt and rt.worktree_path and rt.project_id != hub.active_project()["id"]:
        raise HTTPException(409, "El worktree no pertenece al proyecto activo.")
    if not rt or not rt.worktree_path or not rt.repo_root:
        raise HTTPException(status_code=400, detail="Este slot no tiene un worktree activo")
    info = git_ops.get_full_diff(Path(rt.worktree_path), rt.base_sha)
    if info.get("preview_only"):
        raise HTTPException(409, "No se puede aplicar una vista previa con caracteres no UTF-8.")
    try:
        return git_ops.apply_patch(
            Path(rt.repo_root),
            info.get("diff", ""),
            commit_message=req.commit_message if req else None,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/slots/{slot_id}/worktree/cleanup")
async def api_cleanup_worktree(slot_id: int) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if rt and rt.worktree_path and rt.project_id != hub.active_project()["id"]:
        raise HTTPException(409, "El worktree no pertenece al proyecto activo.")
    if not rt or not rt.worktree_path or not rt.repo_root:
        return {"ok": True, "message": "Sin worktree activo"}
    if rt.status == "running" or rt.process is not None or (rt.task and not rt.task.done()):
        raise HTTPException(status_code=409, detail="El worktree sigue en uso.")
    try:
        git_ops.cleanup_worktree(Path(rt.repo_root), Path(rt.worktree_path), rt.worktree_branch)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    rt.worktree_path = None
    rt.worktree_branch = None
    rt.base_sha = None
    await hub.broadcast({"type": "slot_update", "slot": rt.to_public()})
    return {"ok": True, "message": f"Worktree de Slot {slot_id} eliminado"}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=64)
    queue.put_nowait(json.dumps({"type": "state", "state": hub.snapshot()}, ensure_ascii=False))
    hub.clients[ws] = queue

    async def send() -> None:
        try:
            while ws in hub.clients:
                message = await queue.get()
                async with asyncio.timeout(5):
                    await ws.send_text(message)
        except TimeoutError:
            pass
        # Never skip messages silently on a congested connection.
        async with asyncio.timeout(2):
            await ws.close(code=1013)

    async def receive() -> None:
        while True:
            await ws.receive_text()

    tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (WebSocketDisconnect, OSError, TimeoutError):
        pass
    finally:
        hub.clients.pop(ws, None)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="127.0.0.1", port=7700, reload=False)
