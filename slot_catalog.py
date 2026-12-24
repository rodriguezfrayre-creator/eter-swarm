"""Slot capabilities, quota reading, model catalog and recommendation helpers."""

from __future__ import annotations

import json
import os
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import fairy_control
import hierarchy_provider
import ollama_ops
import opencode_ops
import state
from config import GLOBAL_CODEX_MODELS, profile_dir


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
    pdir = state.resolve("profile_dir", profile_dir)(sid)
    verified = fairy_control.live_quota(pdir)
    if verified:
        return _apply_quota_resets(verified)
    qcache = state.quota_cache()
    qscans = state.quota_scans()
    cached = qcache.get(sid)
    scan = qscans.get(sid)
    now = time.monotonic()
    if dashboard and cached and scan and scan[0] == pdir and now - scan[1] < 2:
        return _apply_quota_resets(cached[1])
    if scan and scan[0] != pdir:
        cached = None
    qscans[sid] = (pdir, now)
    sessions = []
    for path in pdir.glob("sessions/**/*.jsonl"):
        try:
            sessions.append((path.stat().st_mtime, path))
        except OSError:  # A session may rotate between directory listing and stat.
            continue
    if not sessions:
        empty = {"available": False, "unlimited": False, "label": "Sin lecturas aún"}
        qcache[sid] = (-1.0, empty)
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
    qcache[sid] = (mtime, result)
    return _apply_quota_resets(result)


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
    slot_cache = state.resolve("profile_dir", profile_dir)(slot_id) / "models_cache.json"
    paths = (slot_cache,) if slot_cache.exists() else (state.resolve("GLOBAL_CODEX_MODELS", GLOBAL_CODEX_MODELS),)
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


