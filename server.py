#!/usr/bin/env python3
"""
.eter Swarm — Phase 1 (MVP Pro + UNIT-06 Fairy Local).
5 isolated Cloud Codex slots + 1 local Ollama slot (RTX 3050 · $0 · VRAM guard),
complete Git worktree integration (untracked + commits + conflict pre-check),
SQLite-persisted pipelines with real QA verdict & auto-repair loop, Quality Gates,
and quota/429 auto-failover.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import cognitive_ops
import db
import docs_ops
import git_ops
import ollama_ops
import opencode_ops
import pdf_ops
import preview_ops
import web_ops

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


def read_slot_quota(slot_cfg: dict[str, Any], opencode_budget_usd: float = 60.0) -> dict[str, Any]:
    """Read real 5h/7d rate-limit quota remaining from Codex sessions or OpenCode Go DB (0 tokens, cached)."""
    if slot_cfg.get("provider") == "ollama":
        return {"available": True, "unlimited": True, "primary_free": 100.0, "secondary_free": 100.0, "label": "∞ Local ($0)"}
    if slot_cfg.get("provider") == "opencode":
        usage = opencode_ops.read_opencode_go_usage(monthly_budget_usd=opencode_budget_usd)
        tot = usage["totals"]
        p_free = float(tot["free_5h_pct"])
        s_free = float(tot["free_7d_pct"])
        return {
            "available": True,
            "unlimited": False,
            "plan": "opencode-go",
            "primary_free": p_free,
            "secondary_free": s_free,
            "monthly_free": float(tot["free_30d_pct"]),
            "cost_30d": tot["cost_30d"],
            "label": f"Go · 5h: {int(round(p_free))}% · 7d: {int(round(s_free))}%",
        }

    sid = int(slot_cfg["id"])
    pdir = profile_dir(sid)
    jfiles = sorted(pdir.glob("sessions/**/*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not jfiles:
        return {"available": False, "unlimited": False, "label": "Sin lecturas aún"}

    latest = jfiles[0]
    try:
        mtime = latest.stat().st_mtime
    except OSError:
        return {"available": False, "unlimited": False, "label": "Sin lecturas aún"}

    cached = _QUOTA_CACHE.get(sid)
    if cached and cached[0] == mtime:
        return cached[1]

    result: dict[str, Any] = {"available": False, "unlimited": False, "label": "Sin lecturas aún"}
    for jf in jfiles[:3]:
        try:
            lines = jf.read_text(encoding="utf-8", errors="replace").splitlines()
            for ln in reversed(lines):
                if "rate_limits" not in ln:
                    continue
                obj = json.loads(ln)
                rl = (obj.get("payload") or {}).get("rate_limits") or obj.get("rate_limits")
                if not rl:
                    continue
                p_used = (rl.get("primary") or {}).get("used_percent")
                s_used = (rl.get("secondary") or {}).get("used_percent")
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
                        "label": f"5h: {int(round(p_free))}% · 7d: {int(round(s_free))}%",
                    }
                    break
            if result.get("available"):
                break
        except Exception:
            continue
    _QUOTA_CACHE[sid] = (mtime, result)
    return result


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
                # Automatically migrate existing configs to include UNIT-06 Fairy Local & UNIT-07 OpenCode Go
                if 6 not in existing_ids:
                    data["slots"].append({**DEFAULT_SLOTS[5], "handle": HANDLE_DEFAULTS[6]})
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
        "slots": [{**s, "handle": HANDLE_DEFAULTS.get(s["id"], f"unit{s['id']}")} for s in DEFAULT_SLOTS],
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


def read_slot_models(slot_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    if slot_cfg.get("provider") == "ollama":
        models = ollama_ops.list_ollama_models()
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
        models = opencode_ops.list_opencode_models()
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
            data = json.loads(path.read_text(encoding="utf-8"))
            raw_models = data.get("models", []) if isinstance(data, dict) else data
            for m in raw_models:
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
        if is_deep and effective_kind in ("architecture", "audit") and "xhigh" in by_slug[chosen_slug]["efforts"]:
            if any(k in low_prompt for k in ("crítico", "integral", "exhaustivo")):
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
                ["bash", "-lc", cmd],
                cwd=str(cwd),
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
        except Exception as exc:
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
        res = subprocess.run([CODEX_BIN, "login", "status"], env=env, capture_output=True, text=True, timeout=4)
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
    events: list[dict[str, Any]] = field(default_factory=list)
    process: asyncio.subprocess.Process | None = None
    done_event: asyncio.Event | None = None
    auth: dict[str, Any] = field(default_factory=lambda: {"logged_in": False, "detail": "Verificando..."})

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
            "events": self.events[-120:],
            "auth": self.auth,
        }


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
        self._restore_from_db()
        self.previews = preview_ops.PreviewManager()
        self.clients: set[WebSocket] = set()
        self.supervisor_event = asyncio.Event()
        self.supervisor_listeners: int = 0
        self.supervisor_typing: bool = False

    def _restore_from_db(self) -> None:
        latest = db.get_latest_runs_by_slot()
        for sid, row in latest.items():
            rt = self.runtimes.get(sid)
            if not rt:
                continue
            rt.run_id = row.get("run_id")
            rt.thread_id = row.get("thread_id")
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
                repo = git_ops.git_repo_root(wt)
                rt.repo_root = str(repo) if repo else None
            rt.status = row.get("status") if row.get("status") in ("done", "error", "stopped") else "idle"

    async def broadcast(self, payload: dict[str, Any]) -> None:
        if not self.clients:
            return
        msg = json.dumps(payload, ensure_ascii=False)
        dead: list[WebSocket] = []
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    def get_slot_cfg(self, slot_id: int) -> dict[str, Any]:
        for s in self.config["slots"]:
            if s["id"] == slot_id:
                return s
        raise HTTPException(status_code=404, detail=f"Slot {slot_id} no existe")

    def find_failover_slot(self, failed_slot_id: int) -> int | None:
        """Pick an available non-reserved, non-cooldown, logged-in fallback slot (cloud first, then UNIT-06 local)."""
        candidates = []
        for s in self.config["slots"]:
            sid = int(s["id"])
            if sid == failed_slot_id:
                continue
            if s.get("reserved"):
                continue
            rt = self.runtimes[sid]
            if rt.status == "running" or rt.in_cooldown():
                continue
            if not rt.auth.get("logged_in"):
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

    def snapshot(self) -> dict[str, Any]:
        proj = self.active_project()
        pid = proj["id"]
        totals = db.get_slot_totals()
        oc_budget = float(self.config.get("opencode_go_monthly_usd") or 60.0)
        oc_usage = opencode_ops.read_opencode_go_usage(monthly_budget_usd=oc_budget)
        slots_out = []
        for s in self.config["slots"]:
            avail = read_slot_models(s)
            rec = supervisor_recommend(s, avail)
            slots_out.append(
                {
                    **s,
                    "available_models": avail,
                    "recommended": rec,
                    "quota": read_slot_quota(s, opencode_budget_usd=oc_budget),
                    "totals": totals.get(s["id"], {"runs": 0, "input_tokens": 0, "output_tokens": 0}),
                    "runtime": self.runtimes[s["id"]].to_public(),
                }
            )
        inbox = db.list_supervisor_inbox(20)
        mcp_registered = False
        if ANTIGRAVITY_MCP_CONFIG.exists():
            try:
                mcp_registered = "eter-swarm" in ANTIGRAVITY_MCP_CONFIG.read_text(encoding="utf-8")
            except OSError:
                pass
        gemini_key = bool(os.environ.get("GEMINI_API_KEY") or self.config.get("gemini_api_key"))
        # Never expose raw API key to frontend snapshot
        safe_cfg = {k: v for k, v in self.config.items() if k != "gemini_api_key"}
        return {
            "config": safe_cfg,
            "active_project": proj,
            "projects": db.list_projects(),
            "docs": docs_ops.read_all_docs(pid),
            "slots": slots_out,
            "recent_runs": db.get_recent_runs(25, project_id=pid),
            "kanban": db.list_kanban(project_id=pid),
            "pipelines": db.list_pipelines(15, project_id=pid),
            "chat_messages": db.list_chat_messages(pid, 80),
            "knowledge": db.list_knowledge_entries(40),
            "library_docs": db.list_library_docs(),
            "opencode_usage": oc_usage,
            "supervisor_inbox": inbox,
            "antigravity_bridge": {
                "mcp_registered": mcp_registered,
                "gemini_api_configured": gemini_key,
                "listener_active": self.supervisor_listeners > 0,
                "supervisor_typing": self.supervisor_typing,
                "pending_count": sum(1 for x in inbox if x.get("status") == "pending"),
            },
            "previews": self.previews.status_all(),
            "game_mode": ollama_ops.is_game_mode_active(),
            "codex_bin": CODEX_BIN,
            "eter_theme": read_eter_theme(),
        }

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
    ) -> dict[str, Any]:
        scfg = self.get_slot_cfg(slot_id)
        rt = self.runtimes[slot_id]

        # VRAM guard for UNIT-06 Fairy Local when gaming mode is active
        if scfg.get("provider") == "ollama" and ollama_ops.is_game_mode_active():
            ollama_ops.unload_loaded_models()
            raise HTTPException(
                status_code=409,
                detail="Modo Juego activo: Fairy Local (RTX 3050) liberó la VRAM para tu juego.",
            )

        if rt.status == "running" and rt.process is not None:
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

        if reuse_existing_worktree and rt.worktree_path and Path(rt.worktree_path).exists():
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
                wt_path, wt_branch, base_sha = git_ops.create_worktree(repo, slot_id, run_id)
                eff_cwd = wt_path

        resume_tid = rt.thread_id if (resume and scfg.get("provider") != "ollama") else None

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
        rt.events = [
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
        ]

        proj = self.active_project()
        effective_prompt = prompt
        if proj.get("inject_context") and len(prompt) > 45 and not resume_tid:
            ctx = docs_ops.build_injected_context(proj["id"], proj["name"])
            effective_prompt = f"{ctx}\n\n---\n[TAREA ASIGNADA]\n{prompt}"

        if kanban_id:
            db.update_kanban_fields(kanban_id, column_name="running", run_id=run_id, slot_id=slot_id)

        await self.broadcast({"type": "slot_update", "slot": rt.to_public()})
        if scfg.get("provider") == "ollama":
            asyncio.create_task(
                self._run_ollama(
                    rt,
                    scfg,
                    effective_prompt,
                    eff_cwd,
                    chosen_model,
                    proj["id"],
                    web_mode=web_mode,
                    auto_learn=auto_learn,
                    cognitive_mode=cognitive_mode,
                    raw_user_query=raw_user_query or prompt,
                    images=img_list,
                )
            )
        elif scfg.get("provider") == "opencode":
            asyncio.create_task(
                self._run_opencode(
                    rt,
                    scfg,
                    effective_prompt,
                    eff_cwd,
                    chosen_model,
                    img_list,
                    resume_tid,
                    proj["id"],
                )
            )
        else:
            asyncio.create_task(
                self._run_codex(
                    rt, scfg, effective_prompt, eff_cwd, chosen_model, chosen_effort, chosen_sandbox, img_list, resume_tid, allow_failover, proj["id"]
                )
            )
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

    async def _run_ollama(
        self,
        rt: SlotRuntime,
        scfg: dict[str, Any],
        prompt: str,
        eff_cwd: Path,
        model: str,
        project_id: str,
        web_mode: str = "auto",
        auto_learn: bool = True,
        cognitive_mode: str = "auto",
        raw_user_query: str = "",
        images: list[str] | None = None,
    ) -> None:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[tuple[str, dict[str, int] | None] | None] = asyncio.Queue()

        async def _emit_tool(msg: str) -> None:
            ev = {"ts": time.time(), "kind": "tool", "text": msg}
            rt.events.append(ev)
            await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

        def _emit_tool_threadsafe(msg: str) -> None:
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
            rt.finished_at = time.time()
            await self.broadcast({"type": "slot_update", "slot": rt.to_public()})
            if rt.done_event:
                rt.done_event.set()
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

        sys_prompt = (
            "Eres UNIT-06 · Fairy Local, agente cognitivo local de última generación corriendo en Ollama (RTX 3050) "
            "bajo el Supervisor Antigravity dentro de .eter Swarm. Responde en español, claro, preciso y en Markdown.\n"
            "Prioriza siempre los datos de herramientas locales, cálculos verificados, memoria `KNOWLEDGE.md` y fuentes web en vivo "
            "(citando como [1], [2]). Nunca inventes resultados, fechas ni archivos que no hayas verificado.\n\n"
            f"{grounding}"
        )

        _, clean_user_prompt = cognitive_ops.parse_cognitive_command(prompt)
        final_prompt = clean_user_prompt or prompt

        # 6. Multi-turn chat memory (last 8 turns), selective native think, and safe local tools
        raw_hist = db.list_chat_messages(project_id, 12)
        if raw_hist and raw_hist[-1].get("role") == "user" and (raw_hist[-1].get("content") or "").strip() == query_for_tools:
            raw_hist = raw_hist[:-1]
        chat_history = [
            {"role": m["role"], "content": m.get("content") or ""}
            for m in raw_hist[-8:]
            if m.get("role") in ("user", "assistant")
        ]

        use_think = eff_mode in ("reflect", "deep")
        low_q = query_for_tools.lower()
        use_tools = bool(
            eff_cwd.is_dir()
            and (
                eff_mode in ("reflect", "deep")
                or cognitive_ops.should_inspect_repo(query_for_tools)
                or any(k in low_q for k in ("pytest", "test", "prueba", "git", "diff", "archivo", "repo", "error", "bug", "busca", "revisa", "lee "))
            )
        )
        if use_tools and "Tools" not in rt.cognitive_mode:
            rt.cognitive_mode += " + Tools"

        def worker() -> None:
            try:
                for piece, usage in ollama_ops.stream_ollama_chat(
                    model=model,
                    prompt=final_prompt,
                    system_prompt=sys_prompt,
                    cwd=str(eff_cwd),
                    think=use_think,
                    images=images,
                    history=chat_history,
                    enable_tools=use_tools,
                    on_status=_emit_tool_threadsafe,
                ):
                    loop.call_soon_threadsafe(q.put_nowait, (piece, usage))
            except Exception as exc:
                loop.call_soon_threadsafe(q.put_nowait, (f"__ERR__:{exc}", None))
            finally:
                loop.call_soon_threadsafe(q.put_nowait, None)

        fut = loop.run_in_executor(None, worker)
        chunks: list[str] = []
        buf = ""
        try:
            while True:
                item = await q.get()
                if item is None:
                    break
                piece, usage = item
                if piece.startswith("__ERR__:"):
                    rt.status = "error"
                    rt.exit_code = 1
                    ev = {"ts": time.time(), "kind": "stderr", "text": piece[8:]}
                    rt.events.append(ev)
                    await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})
                    break
                if piece:
                    chunks.append(piece)
                    buf += piece
                    if "\n" in buf or len(buf) >= 48:
                        ev = {"ts": time.time(), "kind": "assistant", "text": buf}
                        rt.events.append(ev)
                        await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})
                        buf = ""
                if usage:
                    rt.usage = usage
            await fut
            if buf:
                ev = {"ts": time.time(), "kind": "assistant", "text": buf}
                rt.events.append(ev)
                await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})
            rt.last_message = "".join(chunks).strip()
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
                    rt.events.append(ev_k)
                ev = {
                    "ts": time.time(),
                    "kind": "system",
                    "text": f"Ollama [{rt.cognitive_mode}] completado (in:{rt.usage.get('input_tokens', 0)} · out:{rt.usage.get('output_tokens', 0)} · $0)",
                }
                rt.events.append(ev)
        except Exception as exc:
            rt.status = "error"
            rt.exit_code = 1
            rt.events.append({"ts": time.time(), "kind": "stderr", "text": f"Excepción Ollama: {exc}"})
        finally:
            rt.process = None
            rt.finished_at = time.time()
            db.save_run(
                {
                    "run_id": rt.run_id,
                    "project_id": project_id,
                    "mission_id": rt.mission_id,
                    "slot_id": rt.slot_id,
                    "thread_id": None,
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
                    "last_message": rt.last_message[:12000],
                    "started_at": rt.started_at,
                    "finished_at": rt.finished_at,
                }
            )
            if rt.kanban_id:
                db.update_kanban_fields(rt.kanban_id, column_name=("review" if rt.status == "done" else "backlog"))
            if rt.status == "done":
                send_desktop_notify(f"{scfg['code']} · Fairy Local terminó ($0)", (rt.last_message or "Listo")[:120])
            if rt.done_event:
                rt.done_event.set()
            await self.broadcast({"type": "state", "state": self.snapshot()})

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
    ) -> None:
        cmd = opencode_ops.build_opencode_cmd(model=model, prompt=prompt, session_id=resume_tid, images=images)
        env = os.environ.copy()
        opencode_dir = str(Path.home() / ".opencode" / "bin")
        if opencode_dir not in env.get("PATH", ""):
            env["PATH"] = f"{opencode_dir}:{env.get('PATH', '')}"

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
                    rt.events.append(ev)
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
                    rt.events.append(ev)
                    await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})
                    continue

                parsed = opencode_ops.parse_opencode_event(ev_obj)
                if parsed["session_id"]:
                    rt.thread_id = parsed["session_id"]
                if parsed["usage"]:
                    rt.usage["input_tokens"] = rt.usage.get("input_tokens", 0) + parsed["usage"].get("input_tokens", 0)
                    rt.usage["output_tokens"] = rt.usage.get("output_tokens", 0) + parsed["usage"].get("output_tokens", 0)
                if parsed["kind"] and parsed["text"]:
                    if parsed["kind"] == "assistant":
                        msg_parts.append(parsed["text"])
                    ev = {"ts": time.time(), "kind": parsed["kind"], "text": parsed["text"]}
                    rt.events.append(ev)
                    await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

            rc = await proc.wait()
            await err_task
            rt.exit_code = rc
            rt.last_message = "\n\n".join(p.strip() for p in msg_parts if p.strip()).strip()
            if rt.status != "stopped":
                rt.status = "done" if rc == 0 else "error"

            proj = self.active_project()
            if rt.status == "done" and (proj.get("quality_gates") or []):
                gates = await asyncio.get_running_loop().run_in_executor(
                    None, run_quality_gates, eff_cwd, proj["quality_gates"]
                )
                rt.quality_gates = gates
                summary_g = " | ".join(f"{'OK' if g['ok'] else 'FAIL'} {g['command']}" for g in gates)
                ev_g = {"ts": time.time(), "kind": "system", "text": f"Quality Gates: {summary_g}"}
                rt.events.append(ev_g)
                await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev_g})
        except Exception as exc:
            rt.status = "error"
            rt.exit_code = 1
            rt.events.append({"ts": time.time(), "kind": "stderr", "text": f"Excepción OpenCode: {exc}"})
        finally:
            rt.process = None
            rt.finished_at = time.time()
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
                    "last_message": rt.last_message[:12000],
                    "started_at": rt.started_at,
                    "finished_at": rt.finished_at,
                }
            )
            if rt.kanban_id:
                db.update_kanban_fields(rt.kanban_id, column_name=("review" if rt.status == "done" else "backlog"))
            if rt.status == "done":
                send_desktop_notify(f"{scfg['code']} · {scfg['name']} terminó", (rt.last_message or "Listo")[:120])
            if rt.done_event:
                rt.done_event.set()
            await self.broadcast({"type": "state", "state": self.snapshot()})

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

        if resume_tid:
            cmd = [CODEX_BIN, "exec", "resume", "--json", "--skip-git-repo-check", "-o", str(last_msg_file)]
            if model:
                cmd.extend(["-m", model])
            if effort in VALID_EFFORTS:
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            for img in images:
                cmd.extend(["-i", img])
            cmd.extend([resume_tid, "-"])
        else:
            cmd = [
                CODEX_BIN,
                "exec",
                "--json",
                "-C",
                str(eff_cwd),
                "-s",
                sandbox,
                "--skip-git-repo-check",
                "-o",
                str(last_msg_file),
            ]
            if is_ollama:
                cmd.extend(["--oss", "--local-provider", "ollama"])
            if model:
                cmd.extend(["-m", model])
            if not is_ollama and effort in VALID_EFFORTS:
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            for img in images:
                cmd.extend(["-i", img])
            cmd.append("-")

        env = os.environ.copy()
        if not is_ollama:
            env["CODEX_HOME"] = str(profile_dir(rt.slot_id))
        env["NO_COLOR"] = "1"

        stderr_chunks: list[str] = []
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
                        stderr_chunks.append(ev.get("text", ""))
                    if meta.get("model"):
                        rt.active_model = meta["model"]
                    if meta.get("thread_id"):
                        rt.thread_id = meta["thread_id"]
                    if meta.get("usage"):
                        rt.usage = meta["usage"]
                    rt.events.append(ev)
                    if ev.get("kind") == "assistant" and ev.get("text"):
                        rt.last_message = ev["text"]
                    await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

            async def read_stderr() -> None:
                assert proc.stderr is not None
                while True:
                    line = await _readline_unlimited(proc.stderr)
                    if not line:
                        break
                    raw = line.decode("utf-8", errors="replace").strip()
                    if not raw:
                        continue
                    stderr_chunks.append(raw)
                    ev = {"ts": time.time(), "kind": "stderr", "text": raw}
                    rt.events.append(ev)
                    await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

            await asyncio.gather(read_stdout(), read_stderr())
            rc = await proc.wait()
            rt.exit_code = rc
            if last_msg_file.exists():
                txt = last_msg_file.read_text(encoding="utf-8", errors="replace").strip()
                if txt:
                    rt.last_message = txt
            if rt.status != "stopped":
                rt.status = "done" if rc == 0 else "error"

            # Auto-failover on quota / 429 errors
            if rt.status == "error" and allow_failover and is_quota_error("\n".join(stderr_chunks)):
                rt.cooldown_until = time.time() + 900  # 15 min cooldown
                fb_slot = self.find_failover_slot(rt.slot_id)
                if fb_slot:
                    rt.failover_to = fb_slot
                    rt.events.append(
                        {
                            "ts": time.time(),
                            "kind": "system",
                            "text": f"Cuota/429 detectada → cooldown 15m y failover automático a Slot {fb_slot}.",
                        }
                    )
                    send_desktop_notify(
                        f"Failover automático · {scfg['code']} → Slot {fb_slot}",
                        "Cuota/429 detectada; reasignando tarea sin interrupción.",
                    )
                    asyncio.create_task(
                        self.dispatch_slot(
                            slot_id=fb_slot,
                            prompt=prompt,
                            cwd=rt.cwd,
                            use_worktree=bool(rt.worktree_path),
                            images=images,
                            sandbox=sandbox,
                            auto_route=True,
                            allow_failover=False,
                            mission_id=rt.mission_id,
                            kanban_id=rt.kanban_id,
                        )
                    )
        except Exception as exc:
            rt.status = "error"
            rt.events.append({"ts": time.time(), "kind": "stderr", "text": f"Excepción: {exc}"})
        finally:
            rt.process = None
            rt.finished_at = time.time()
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
                    "last_message": rt.last_message[:12000],
                    "started_at": rt.started_at,
                    "finished_at": rt.finished_at,
                }
            )
            if rt.kanban_id and not rt.failover_to:
                next_col = "review" if rt.status == "done" else "backlog"
                db.update_kanban_fields(rt.kanban_id, column_name=next_col)
            if rt.status == "done":
                send_desktop_notify(
                    f"{scfg['code']} · {scfg['name']} terminó",
                    f"{rt.active_model} ({rt.active_effort}) — {(rt.last_message or 'Listo')[:120]}",
                )
            elif rt.status == "error" and not rt.failover_to:
                send_desktop_notify(f"{scfg['code']} falló", f"Exit {rt.exit_code}", urgency="critical")
            if rt.done_event:
                rt.done_event.set()
            await self.broadcast({"type": "state", "state": self.snapshot()})

    async def stop_slot(self, slot_id: int) -> dict[str, Any]:
        rt = self.runtimes.get(slot_id)
        if not rt:
            raise HTTPException(status_code=404, detail="Slot no existe")
        if rt.process is not None and rt.process.returncode is None:
            rt.status = "stopped"
            try:
                rt.process.terminate()
                await asyncio.wait_for(rt.process.wait(), timeout=3)
            except Exception:
                try:
                    rt.process.kill()
                except Exception:
                    pass
            rt.events.append({"ts": time.time(), "kind": "system", "text": "Detenido por el supervisor."})
            await self.broadcast({"type": "slot_update", "slot": rt.to_public()})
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
                mission_id=pid,
            )
            await self.runtimes[qa_slot].done_event.wait()
            if self.runtimes[qa_slot].status != "done":
                return "UNKNOWN"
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
                    mission_id=pid,
                )
                await self.runtimes[planner_slot].done_event.wait()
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
                    mission_id=pid,
                )
                await self.runtimes[builder_slot].done_event.wait()
                if self.runtimes[builder_slot].status != "done":
                    raise RuntimeError("Etapa 2 (Implementación) falló")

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
                        mission_id=pid,
                    )
                    await self.runtimes[builder_slot].done_event.wait()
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
            except Exception as exc:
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
        return {"ts": now, "kind": "system", "text": f"Turno completado (in:{in_tok} · out:{out_tok} tokens)"}, meta
    return {"ts": now, "kind": "event", "text": ev_type}, meta


def read_eter_theme() -> dict[str, str]:
    if ETER_THEME_FILE.exists():
        try:
            return json.loads(ETER_THEME_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {"name": "evernight", "c1": "#c08cf2", "c2": "#8ea3ff", "c3": "#ff75ac", "border": "#c8b6ff"}


hub = SwarmHub()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    asyncio.create_task(hub.refresh_auth())
    yield
    hub.previews.stop_all()


app = FastAPI(title=".eter Swarm Mission Control — Phase 3 Studio", lifespan=lifespan)


@app.middleware("http")
async def _no_stale_static_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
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


class DispatchReq(BaseModel):
    prompt: str = Field(..., min_length=1)
    cwd: str | None = None
    use_worktree: bool = False
    resume: bool = False
    images: list[str] = Field(default_factory=list)
    model: str | None = None
    effort: str | None = None
    sandbox: str | None = None
    auto_route: bool = True


class MissionReq(BaseModel):
    title: str = "Misión Swarm"
    mode: str = "broadcast"
    cwd: str | None = None
    use_worktree: bool = False
    auto_route: bool = True
    images: list[str] = Field(default_factory=list)
    slots: list[int] = Field(default_factory=lambda: [1, 3, 4, 5])
    prompt: str = ""
    per_slot_prompts: dict[str, str] = Field(default_factory=dict)


class DiffFeedbackReq(BaseModel):
    feedback: str = Field(..., min_length=1)


class ApplyPatchReq(BaseModel):
    commit_message: str | None = None


class UploadImageReq(BaseModel):
    filename: str = "captura.png"
    data_url: str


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


class ChatReq(BaseModel):
    message: str = Field(..., min_length=1)
    slots: list[int] = Field(default_factory=lambda: [1])
    resume: bool = False
    images: list[str] = Field(default_factory=list)
    web_mode: str = "auto"
    auto_learn: bool = True
    cognitive_mode: str = "auto"


class SupervisorReplyReq(BaseModel):
    content: str = Field(..., min_length=1)
    inbox_id: str | None = None
    save_as_rule: bool = False
    rule_topic: str | None = None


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


class PipelineReq(BaseModel):
    title: str = "Pipeline 3-Etapas"
    goal: str = Field(..., min_length=1)
    cwd: str | None = None
    planner_slot: int = 1
    builder_slot: int = 3
    qa_slot: int = 4
    images: list[str] = Field(default_factory=list)
    quality_gates: list[str] | None = None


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


def _call_gemini_supervisor_sync(api_key: str, model: str, system_prompt: str, prompt: str) -> str:
    """Optional live Gemini API call for UNIT-00 · Antigravity Supervisor when GEMINI_API_KEY is set."""
    import urllib.request

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=45.0) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    cands = data.get("candidates") or []
    parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
    return "".join(p.get("text", "") for p in parts).strip()


MENTION_RE = re.compile(r"@([a-zA-Z0-9_-]+)")


def parse_chat_mentions(
    message: str,
    slots_cfg: list[dict[str, Any]],
    branding: dict[str, Any] | None = None,
) -> list[int]:
    """Parse @mentions in a Chat Estudio message into ordered unique slot IDs (0=Supervisor, 1..6=Units)."""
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


@app.post("/api/chat")
async def api_chat_send(req: ChatReq) -> dict[str, Any]:
    proj = hub.active_project()
    pid = proj["id"]
    branding = hub.config.get("branding") or DEFAULT_BRANDING
    user_label = branding.get("user_name") or "Eter"
    sup_label = branding.get("supervisor_name") or "Antigravity"
    prev_msgs = db.list_chat_messages(pid, 24)[-10:]
    raw_msg = req.message.strip()
    user_msg = db.add_chat_message(
        {
            "id": uuid.uuid4().hex[:10],
            "project_id": pid,
            "role": "user",
            "slot_id": None,
            "content": raw_msg,
            "images": req.images,
        }
    )
    await hub.broadcast({"type": "state", "state": hub.snapshot()})

    # Build rich multi-agent debate history so every unit sees who said what
    slot_names = {int(s["id"]): f"{s['code']} · {s['name']}" for s in hub.config["slots"]}
    slot_names[0] = f"UNIT-00 · {sup_label} Supervisor"
    history_lines = []
    for m in prev_msgs:
        who = f"Tú ({user_label})" if m["role"] == "user" else slot_names.get(m.get("slot_id"), f"Slot {m.get('slot_id')}")
        history_lines.append(f"{who}: {(m.get('content') or '')[:460]}")
    chat_prompt = raw_msg
    if history_lines and not req.resume:
        chat_prompt = (
            "Sala de Debate grupal (últimos mensajes):\n"
            + "\n".join(history_lines)
            + f"\n\nMensaje actual de {user_label}:\n"
            + chat_prompt
            + "\n\nResponde participando en el debate de forma directa y constructiva."
        )

    # Resolve targets: explicit @mentions ALWAYS take precedence in Debate Room or anywhere!
    mentioned_slots = parse_chat_mentions(raw_msg, hub.config["slots"], branding=branding)
    if mentioned_slots:
        target_slots = mentioned_slots
    elif req.slots == [-1]:
        # Sala de Debate without @mention: post as room note without waking any agent
        return {"ok": True, "user_message": user_msg, "launched": [], "errors": [], "note_only": True}
    else:
        target_slots = [int(x) for x in req.slots if int(x) >= 0]

    launched, errors = [], []
    for sid in target_slots:
        if int(sid) == 0:
            # UNIT-00 · Supervisor live event-driven agent / MCP Inbox / optional Gemini Live
            inbox_item = db.add_supervisor_inbox(
                {
                    "id": uuid.uuid4().hex[:10],
                    "project_id": pid,
                    "message": raw_msg,
                    "images": req.images,
                    "status": "pending",
                }
            )
            send_desktop_notify("UNIT-00 · Antigravity (@antigravity)", f"Eter te mencionó: {raw_msg[:110]}")
            api_key = os.environ.get("GEMINI_API_KEY") or hub.config.get("gemini_api_key") or ""
            g_model = hub.config.get("gemini_model") or "gemini-2.5-flash"

            if hub.supervisor_listeners > 0:
                # Zero-CPU reactive Antigravity agent is connected and waiting right now!
                hub.supervisor_typing = True
                hub.supervisor_event.set()
                await hub.broadcast({"type": "state", "state": hub.snapshot()})
                launched.append({"slot_id": 0, "mode": "antigravity-live-agent", "inbox_id": inbox_item["id"]})
            elif api_key:
                hub.supervisor_typing = True
                await hub.broadcast({"type": "state", "state": hub.snapshot()})

                async def _run_gemini_sup(iid: str, p_id: str, prompt_txt: str, key: str, mdl: str) -> None:
                    loop = asyncio.get_running_loop()
                    ctx_doc = docs_ops.build_injected_context(p_id, proj["name"], max_chars=2600)
                    sys_p = (
                        "Eres UNIT-00 · Antigravity Supervisor dentro de la Sala de Debate de .eter Swarm, dirigiendo a las 6 unidades "
                        "(UNIT-01..05 Cloud Codex + UNIT-06 Fairy Local). Responde en español, técnico, directo y en Markdown.\n\n"
                        f"{ctx_doc}"
                    )
                    try:
                        reply_txt = await loop.run_in_executor(None, _call_gemini_supervisor_sync, key, mdl, sys_p, prompt_txt)
                    except Exception as exc:
                        reply_txt = f"Error llamando a Gemini Live ({mdl}): {exc}\n\nEl mensaje sigue en tu buzón MCP (`#{iid}`)."
                    finally:
                        hub.supervisor_typing = False
                    db.resolve_supervisor_inbox(iid, reply_txt)
                    db.add_chat_message(
                        {
                            "id": uuid.uuid4().hex[:10],
                            "project_id": p_id,
                            "role": "assistant",
                            "slot_id": 0,
                            "model": mdl,
                            "cognitive_mode": "Supervisor Live",
                            "content": reply_txt,
                        }
                    )
                    await hub.broadcast({"type": "state", "state": hub.snapshot()})

                asyncio.create_task(_run_gemini_sup(inbox_item["id"], pid, chat_prompt, api_key, g_model))
                launched.append({"slot_id": 0, "mode": "gemini-live", "inbox_id": inbox_item["id"]})
            else:
                hub.supervisor_event.set()
                db.add_chat_message(
                    {
                        "id": uuid.uuid4().hex[:10],
                        "project_id": pid,
                        "role": "assistant",
                        "slot_id": 0,
                        "model": "antigravity-mcp",
                        "cognitive_mode": "Buzón MCP",
                        "content": (
                            f"**Recibido en el buzón de Antigravity Supervisor** (`#{inbox_item['id']}`).\n\n"
                            "- El escucha en vivo no está activo en este instante, pero tu mensaje quedó en mi buzón MCP.\n"
                            "- Dime en Antigravity *\"activa escucha Swarm\"* o *\"revisa el buzón\"* para que responda directo aquí."
                        ),
                    }
                )
                await hub.broadcast({"type": "state", "state": hub.snapshot()})
                launched.append({"slot_id": 0, "mode": "mcp-inbox", "inbox_id": inbox_item["id"]})
            continue

        try:
            r = await hub.dispatch_slot(
                slot_id=int(sid),
                prompt=chat_prompt,
                cwd=proj["cwd"],
                use_worktree=False,
                resume=req.resume,
                images=req.images,
                sandbox="read-only",
                auto_route=True,
                web_mode=req.web_mode,
                auto_learn=req.auto_learn,
                cognitive_mode=req.cognitive_mode,
                raw_user_query=raw_msg,
            )
            launched.append(r)

            async def _capture_reply(slot_id: int, proj_id: str) -> None:
                rt = hub.runtimes[slot_id]
                if rt.done_event:
                    await rt.done_event.wait()
                text = (rt.last_message or "").strip() or f"(Estado: {rt.status})"
                db.add_chat_message(
                    {
                        "id": uuid.uuid4().hex[:10],
                        "project_id": proj_id,
                        "role": "assistant",
                        "slot_id": slot_id,
                        "model": rt.active_model,
                        "effort": rt.active_effort,
                        "content": text,
                        "sources": rt.web_sources,
                        "learned_id": rt.learned_entry_id,
                        "cognitive_mode": rt.cognitive_mode,
                    }
                )
                await hub.broadcast({"type": "state", "state": hub.snapshot()})

            asyncio.create_task(_capture_reply(int(sid), pid))
        except HTTPException as exc:
            errors.append({"slot_id": sid, "error": exc.detail})
            db.add_chat_message(
                {
                    "id": uuid.uuid4().hex[:10],
                    "project_id": pid,
                    "role": "assistant",
                    "slot_id": int(sid),
                    "model": "aviso",
                    "content": f"No se pudo enviar a Slot {sid}: {exc.detail}",
                }
            )
            await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "user_message": user_msg, "launched": launched, "errors": errors}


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
            except asyncio.TimeoutError:
                return {"ok": True, "timeout": True, "pending": []}
            pending = db.list_supervisor_inbox(10, only_pending=True)

        proj = hub.active_project()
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


@app.post("/api/supervisor/reply")
async def api_supervisor_reply(req: SupervisorReplyReq) -> dict[str, Any]:
    """Post an official UNIT-00 · Antigravity Supervisor reply directly into Chat Estudio."""
    hub.supervisor_typing = False
    proj = hub.active_project()
    pid = proj["id"]
    if req.inbox_id:
        db.resolve_supervisor_inbox(req.inbox_id, req.content.strip())
    else:
        pending = db.list_supervisor_inbox(5, only_pending=True)
        if pending:
            db.resolve_supervisor_inbox(pending[0]["id"], req.content.strip())

    learned_id = ""
    if req.save_as_rule:
        entry = hub.save_consolidated_knowledge(
            topic=req.rule_topic or f"Directriz Supervisor: {req.content.strip()[:70]}",
            summary=req.content.strip(),
            sources=[],
            tags="regla,ace,supervisor",
            origin="antigravity-supervisor",
        )
        learned_id = entry["id"]

    msg = db.add_chat_message(
        {
            "id": uuid.uuid4().hex[:10],
            "project_id": pid,
            "role": "assistant",
            "slot_id": 0,
            "model": "Antigravity",
            "effort": "supervisor",
            "cognitive_mode": "Supervisor",
            "learned_id": learned_id,
            "content": req.content.strip(),
        }
    )
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "message": msg, "learned_id": learned_id}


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
    if not ollama_ops.is_game_mode_active():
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
            except Exception:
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
async def api_chat_clear() -> dict[str, Any]:
    proj = hub.active_project()
    db.clear_chat_messages(proj["id"])
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True}


@app.post("/api/slots/{slot_id}/preview/start")
async def api_preview_start(slot_id: int, req: PreviewStartReq | None = None) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt:
        raise HTTPException(status_code=404, detail="Slot no existe")
    proj = hub.active_project()
    target = rt.worktree_path or rt.cwd or proj["cwd"]
    try:
        info = hub.previews.start(slot_id, target, command=req.command if req else None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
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


@app.post("/api/auth/refresh")
async def api_refresh_auth(slot_id: int | None = None) -> dict[str, Any]:
    await hub.refresh_auth(slot_id)
    return {"ok": True, "slots": {k: v.auth for k, v in hub.runtimes.items()}}


@app.post("/api/ollama/unload")
async def api_ollama_unload() -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    unloaded = await loop.run_in_executor(None, ollama_ops.unload_loaded_models)
    return {"ok": True, "unloaded": unloaded, "message": f"VRAM liberada ({len(unloaded)} modelo(s))"}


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
    return opencode_ops.read_opencode_go_usage(monthly_budget_usd=budget)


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


@app.post("/api/uploads")
async def api_upload_image(req: UploadImageReq) -> dict[str, Any]:
    if "," not in req.data_url or not req.data_url.startswith("data:image/"):
        raise HTTPException(status_code=400, detail="Solo se aceptan imágenes en data URL")
    header, b64 = req.data_url.split(",", 1)
    ext = "jpg" if ("jpeg" in header or "jpg" in header) else ("webp" if "webp" in header else "png")
    raw = base64.b64decode(b64)
    if len(raw) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Imagen demasiado grande (máx 12 MB)")
    fname = f"img-{int(time.time())}-{uuid.uuid4().hex[:6]}.{ext}"
    out_path = UPLOADS_DIR / fname
    out_path.write_bytes(raw)
    return {"ok": True, "path": str(out_path), "url": f"/api/uploads/{fname}", "name": req.filename or fname}


@app.get("/api/uploads/{fname}")
async def api_get_upload(fname: str) -> FileResponse:
    safe_name = Path(fname).name
    target = (UPLOADS_DIR / safe_name).resolve()
    if not str(target).startswith(str(UPLOADS_DIR.resolve())) or not target.is_file():
        raise HTTPException(status_code=404, detail="Imagen no encontrada")
    return FileResponse(target)


@app.patch("/api/slots/{slot_id}")
async def api_update_slot(slot_id: int, req: SlotUpdateReq) -> dict[str, Any]:
    scfg = hub.get_slot_cfg(slot_id)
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
        f'echo "=== Login .eter Swarm · {scfg["code"]} ({scfg["name"]}) ===";'
        f'echo "CODEX_HOME={pdir}";'
        f'CODEX_HOME="{pdir}" "{CODEX_BIN}" login;'
        f'echo ""; echo "Listo. Cierra esta ventana y pulsa Verificar cuentas."'
    )
    subprocess.Popen([kitty, "--title", f"Swarm Login · {scfg['code']}", "-e", "bash", "-c", cmd])
    return {"ok": True, "message": f"Ventana de login abierta en Kitty para {scfg['code']}"}


@app.post("/api/slots/{slot_id}/dispatch")
async def api_dispatch_slot(slot_id: int, req: DispatchReq) -> dict[str, Any]:
    cwd = req.cwd or hub.config.get("default_cwd") or str(Path.home())
    res = await hub.dispatch_slot(
        slot_id=slot_id,
        prompt=req.prompt,
        cwd=cwd,
        use_worktree=req.use_worktree,
        resume=req.resume,
        images=req.images,
        model=req.model,
        effort=req.effort,
        sandbox=req.sandbox,
        auto_route=req.auto_route,
    )
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return res


@app.post("/api/slots/{slot_id}/diff-feedback")
async def api_diff_feedback(slot_id: int, req: DiffFeedbackReq) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt:
        raise HTTPException(status_code=404, detail="Slot no existe")
    cwd = rt.worktree_path or rt.cwd or hub.config.get("default_cwd") or str(Path.home())
    prompt = (
        "[CORRECCIÓN SOBRE DIFF DEL SUPERVISOR]\n"
        f"Aplica la siguiente corrección sobre tus cambios actuales en este workspace:\n\n{req.feedback.strip()}"
    )
    return await hub.dispatch_slot(
        slot_id=slot_id,
        prompt=prompt,
        cwd=cwd,
        use_worktree=False,
        reuse_existing_worktree=bool(rt.worktree_path),
        resume=bool(rt.thread_id),
        auto_route=True,
    )


@app.post("/api/slots/{slot_id}/quality-gates")
async def api_slot_quality_gates(slot_id: int) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt:
        raise HTTPException(status_code=404, detail="Slot no existe")
    target = Path(rt.worktree_path or rt.cwd or hub.config.get("default_cwd") or str(Path.home()))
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
    target = Path(rt.worktree_path) if rt.worktree_path else (Path(rt.cwd) if rt.cwd else None)
    if not target or not target.exists():
        return {"summary": "Sin workspace activo.", "commit_message": ""}
    info = git_ops.get_full_diff(target, rt.base_sha)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, ollama_ops.summarize_diff_and_commit, info.get("diff", ""))


@app.post("/api/missions")
async def api_mission(req: MissionReq) -> dict[str, Any]:
    cwd = req.cwd or hub.config.get("default_cwd") or str(Path.home())
    mission_id = uuid.uuid4().hex[:8]
    launched, errors = [], []

    for sid in req.slots:
        if req.mode == "team":
            slot_prompt = req.per_slot_prompts.get(str(sid), "").strip()
            if not slot_prompt and req.prompt.strip():
                scfg = hub.get_slot_cfg(sid)
                slot_prompt = f"[Rol asignado: {scfg['role']}]\n\n{req.prompt.strip()}"
        else:
            slot_prompt = req.prompt.strip()
        if not slot_prompt:
            continue
        try:
            r = await hub.dispatch_slot(
                slot_id=sid,
                prompt=slot_prompt,
                cwd=cwd,
                use_worktree=req.use_worktree,
                images=req.images,
                auto_route=req.auto_route,
                mission_id=mission_id,
            )
            launched.append(r)
        except HTTPException as exc:
            errors.append({"slot_id": sid, "error": exc.detail})

    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"mission_id": mission_id, "launched": launched, "errors": errors}


@app.post("/api/pipeline")
async def api_pipeline(req: PipelineReq) -> dict[str, Any]:
    cwd = req.cwd or hub.config.get("default_cwd") or str(Path.home())
    return await hub.run_pipeline(
        title=req.title,
        goal=req.goal,
        cwd=cwd,
        planner_slot=req.planner_slot,
        builder_slot=req.builder_slot,
        qa_slot=req.qa_slot,
        images=req.images,
        quality_gates=req.quality_gates,
    )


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


@app.post("/api/kanban/run-ready")
async def api_kanban_run_ready() -> dict[str, Any]:
    """Launch all unblocked DAG backlog tasks in parallel across available non-reserved slots."""
    proj = hub.active_project()
    ready = db.get_unblocked_backlog(proj["id"])
    launched, skipped = [], []
    for t in ready:
        sid = int(t["slot_id"])
        scfg = hub.get_slot_cfg(sid)
        if scfg.get("reserved"):
            alt = hub.find_failover_slot(sid)
            if alt:
                sid = alt
            else:
                skipped.append({"id": t["id"], "reason": f"Slot {sid} en reserva"})
                continue
        if hub.runtimes[sid].status == "running":
            skipped.append({"id": t["id"], "reason": f"Slot {sid} ocupado"})
            continue
        try:
            r = await hub.dispatch_slot(
                slot_id=sid,
                prompt=t["prompt"],
                cwd=t["cwd"],
                use_worktree=bool(t["use_worktree"]),
                auto_route=True,
                kanban_id=t["id"],
            )
            launched.append({"task_id": t["id"], **r})
        except HTTPException as exc:
            skipped.append({"id": t["id"], "reason": exc.detail})
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"launched": launched, "skipped": skipped}


@app.post("/api/kanban/{task_id}/launch")
async def api_kanban_launch(task_id: str) -> dict[str, Any]:
    tasks = [t for t in db.list_kanban() if t["id"] == task_id]
    if not tasks:
        raise HTTPException(status_code=404, detail="Tarea no encontrada")
    t = tasks[0]
    dep = (t.get("depends_on") or "").strip()
    if dep:
        parent = next((x for x in db.list_kanban(project_id=t["project_id"]) if x["id"] == dep), None)
        if parent and parent["column_name"] != "done":
            raise HTTPException(status_code=409, detail=f"Bloqueada por dependencia '{parent['title']}' (aún no aprobada)")
    res = await hub.dispatch_slot(
        slot_id=int(t["slot_id"]),
        prompt=t["prompt"],
        cwd=t["cwd"],
        use_worktree=bool(t["use_worktree"]),
        auto_route=True,
        kanban_id=task_id,
    )
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return res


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
    return {"ok": True, "results": [await hub.stop_slot(sid) for sid in list(hub.runtimes.keys())]}


@app.get("/api/slots/{slot_id}/diff")
async def api_slot_diff(slot_id: int) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt:
        raise HTTPException(status_code=404, detail="Slot no existe")
    target = Path(rt.worktree_path) if rt.worktree_path else (Path(rt.cwd) if rt.cwd else None)
    if not target or not target.exists():
        return {"status": "", "diff": "", "files": 0, "worktree": False, "apply_check": {"can_apply": True, "detail": ""}}
    info = git_ops.get_full_diff(target, rt.base_sha)
    info["worktree"] = bool(rt.worktree_path)
    info["branch"] = rt.worktree_branch
    info["quality_gates"] = rt.quality_gates
    if rt.repo_root and info.get("diff"):
        info["apply_check"] = git_ops.check_apply_patch(Path(rt.repo_root), info["diff"])
    else:
        info["apply_check"] = {"can_apply": True, "detail": "Sin cambios"}
    return info


@app.post("/api/slots/{slot_id}/worktree/apply")
async def api_apply_worktree(slot_id: int, req: ApplyPatchReq | None = None) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt or not rt.worktree_path or not rt.repo_root:
        raise HTTPException(status_code=400, detail="Este slot no tiene un worktree activo")
    info = git_ops.get_full_diff(Path(rt.worktree_path), rt.base_sha)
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
    if not rt or not rt.worktree_path or not rt.repo_root:
        return {"ok": True, "message": "Sin worktree activo"}
    git_ops.cleanup_worktree(Path(rt.repo_root), Path(rt.worktree_path), rt.worktree_branch)
    rt.worktree_path = None
    rt.worktree_branch = None
    rt.base_sha = None
    await hub.broadcast({"type": "slot_update", "slot": rt.to_public()})
    return {"ok": True, "message": f"Worktree de Slot {slot_id} eliminado"}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    hub.clients.add(ws)
    try:
        await ws.send_text(json.dumps({"type": "state", "state": hub.snapshot()}, ensure_ascii=False))
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(ws)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="127.0.0.1", port=7700, reload=False)
