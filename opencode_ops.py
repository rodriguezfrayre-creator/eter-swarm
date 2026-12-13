"""OpenCode Go CLI integration (UNIT-07 · Multi-model flat-rate subscription)."""
from __future__ import annotations

import shutil
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any

OPENCODE_BIN = shutil.which("opencode") or str(Path.home() / ".opencode" / "bin" / "opencode")
OPENCODE_DB = Path.home() / ".local" / "share" / "opencode" / "opencode.db"

PREFERRED_GO_ORDER = [
    "opencode-go/deepseek-v4-pro",
    "opencode-go/kimi-k3.1-pro",
    "opencode-go/qwen4-max",
    "opencode-go/glm-5.4",
    "opencode-go/claude-haiku-5-5",
    "opencode-go/minimax-m4",
    "opencode-go/gemini-4-argon",
    "opencode-go/grok-4.7",
    "opencode-go/deepseek-v4.1-flash",
    "opencode-go/glm-5.3",
    "opencode-go/qwen3.8-max",
    "opencode-go/gpt-6-luna",
]

_MODELS_CACHE: tuple[float, list[dict[str, Any]]] | None = None
_USAGE_CACHE: tuple[float, float, dict[str, Any]] | None = None


def read_opencode_go_usage(
    monthly_budget_usd: float = 60.0,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Read real per-model & total OpenCode Go USD/token usage from opencode.db (0 tokens spent, cached)."""
    global _USAGE_CACHE
    import json

    budget = max(5.0, float(monthly_budget_usd or 60.0))
    lim_5h = round(budget * 0.20, 2)
    lim_7d = round(budget * 0.50, 2)
    lim_30d = round(budget, 2)

    target_db = db_path or OPENCODE_DB
    mtime = 0.0
    if target_db.exists():
        try:
            mtime = target_db.stat().st_mtime
        except OSError:
            mtime = 0.0

    if db_path is None and _USAGE_CACHE and _USAGE_CACHE[0] == mtime and _USAGE_CACHE[1] == budget:
        return _USAGE_CACHE[2]

    now_ms = time.time() * 1000.0
    w5h = now_ms - 5 * 3600 * 1000.0
    w7d = now_ms - 7 * 86400 * 1000.0
    w30d = now_ms - 30 * 86400 * 1000.0

    by_model: dict[str, dict[str, Any]] = {}
    tot_5h = tot_7d = tot_30d = tot_all = 0.0
    tot_tok_30d = tot_tok_all = tot_steps_30d = tot_steps_all = 0

    if target_db.exists():
        try:
            con = sqlite3.connect(f"file:{target_db}?mode=ro", uri=True, timeout=2.0)
            try:
                rows = con.execute(
                    "SELECT time_created, data FROM session_message WHERE type = 'assistant'"
                ).fetchall()
            finally:
                con.close()
            for ts, raw in rows:
                if not raw or "opencode-go" not in raw:
                    continue
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                m = d.get("model") or {}
                if m.get("providerID") != "opencode-go":
                    continue
                slug = f"opencode-go/{m.get('id') or 'unknown'}"
                cost = float(d.get("cost") or 0.0)
                tok = d.get("tokens") or {}
                t_sum = int(tok.get("input") or 0) + int(tok.get("output") or 0) + int(tok.get("reasoning") or 0)

                rec = by_model.setdefault(
                    slug,
                    {
                        "cost_5h": 0.0,
                        "cost_7d": 0.0,
                        "cost_30d": 0.0,
                        "cost_all": 0.0,
                        "tokens_30d": 0,
                        "tokens_all": 0,
                        "steps_30d": 0,
                        "steps_all": 0,
                    },
                )
                rec["cost_all"] += cost
                rec["tokens_all"] += t_sum
                rec["steps_all"] += 1
                tot_all += cost
                tot_tok_all += t_sum
                tot_steps_all += 1

                if ts >= w30d:
                    rec["cost_30d"] += cost
                    rec["tokens_30d"] += t_sum
                    rec["steps_30d"] += 1
                    tot_30d += cost
                    tot_tok_30d += t_sum
                    tot_steps_30d += 1
                if ts >= w7d:
                    rec["cost_7d"] += cost
                    tot_7d += cost
                if ts >= w5h:
                    rec["cost_5h"] += cost
                    tot_5h += cost
        except Exception:
            pass

    def _free_pct(used: float, limit: float) -> float:
        if limit <= 0:
            return 100.0
        return max(0.0, min(100.0, round((1.0 - (used / limit)) * 100.0, 1)))

    catalog = list_opencode_models()
    seen: set[str] = set()
    models_out: list[dict[str, Any]] = []

    def _build_row(slug: str, display_name: str) -> dict[str, Any]:
        u = by_model.get(slug) or {}
        c5 = round(float(u.get("cost_5h") or 0.0), 4)
        c7 = round(float(u.get("cost_7d") or 0.0), 4)
        c30 = round(float(u.get("cost_30d") or 0.0), 4)
        call = round(float(u.get("cost_all") or 0.0), 4)
        return {
            "slug": slug,
            "display_name": display_name,
            "cost_5h": c5,
            "cost_7d": c7,
            "cost_30d": c30,
            "cost_all": call,
            "free_5h_pct": _free_pct(c5, lim_5h),
            "free_7d_pct": _free_pct(c7, lim_7d),
            "free_30d_pct": _free_pct(c30, lim_30d),
            "tokens_30d": int(u.get("tokens_30d") or 0),
            "tokens_all": int(u.get("tokens_all") or 0),
            "steps_30d": int(u.get("steps_30d") or 0),
            "steps_all": int(u.get("steps_all") or 0),
        }

    for m in catalog:
        slug = m["slug"]
        seen.add(slug)
        models_out.append(_build_row(slug, m["display_name"]))
    for slug in by_model:
        if slug not in seen:
            models_out.append(_build_row(slug, _pretty_name(slug)))

    result = {
        "db_found": target_db.exists(),
        "limits": {
            "monthly_usd": lim_30d,
            "weekly_usd": lim_7d,
            "five_hour_usd": lim_5h,
        },
        "totals": {
            "cost_5h": round(tot_5h, 4),
            "cost_7d": round(tot_7d, 4),
            "cost_30d": round(tot_30d, 4),
            "cost_all": round(tot_all, 4),
            "free_5h_pct": _free_pct(tot_5h, lim_5h),
            "free_7d_pct": _free_pct(tot_7d, lim_7d),
            "free_30d_pct": _free_pct(tot_30d, lim_30d),
            "tokens_30d": tot_tok_30d,
            "tokens_all": tot_tok_all,
            "steps_30d": tot_steps_30d,
            "steps_all": tot_steps_all,
        },
        "models": models_out,
    }
    if db_path is None:
        _USAGE_CACHE = (mtime, budget, result)
    return result


def is_opencode_installed() -> bool:
    return Path(OPENCODE_BIN).is_file()


def _pretty_name(slug: str) -> str:
    short = slug.split("/", 1)[1] if "/" in slug else slug
    parts = short.replace("_", "-").split("-")
    acronyms = {"glm": "GLM", "gpt": "GPT", "hy4": "HY4", "pro": "Pro", "max": "Max", "flash": "Flash", "plus": "Plus"}
    titled = [acronyms.get(p.lower(), p.capitalize()) for p in parts]
    return " ".join(titled) + " (Go)"


def list_opencode_models(force: bool = False) -> list[dict[str, Any]]:
    global _MODELS_CACHE
    now = time.time()
    if not force and _MODELS_CACHE and (now - _MODELS_CACHE[0]) < 120.0:
        return _MODELS_CACHE[1]
    if not is_opencode_installed():
        return []
    try:
        proc = subprocess.run(
            [OPENCODE_BIN, "models"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        raw_slugs = [
            ln.strip()
            for ln in (proc.stdout or "").splitlines()
            if ln.strip().startswith("opencode-go/")
        ]
    except Exception:
        raw_slugs = []

    if not raw_slugs:
        return []

    pref_idx = {slug: i for i, slug in enumerate(PREFERRED_GO_ORDER)}
    ordered = sorted(raw_slugs, key=lambda s: (pref_idx.get(s, 999), s))
    out = [
        {
            "slug": slug,
            "display_name": _pretty_name(slug),
            "description": "Suscripción OpenCode Go · Cuota independiente de Codex",
            "context_window": 200000,
            "default_effort": "medium",
            "efforts": ["low", "medium", "high"],
        }
        for slug in ordered
    ]
    _MODELS_CACHE = (now, out)
    return out


def opencode_status() -> dict[str, Any]:
    if not is_opencode_installed():
        return {"logged_in": False, "detail": "CLI opencode no instalado"}
    models = list_opencode_models()
    if not models:
        return {"logged_in": False, "detail": "Sin modelos opencode-go conectados"}
    return {
        "logged_in": True,
        "detail": f"OpenCode Go activo · {len(models)} modelos",
        "models": [m["slug"] for m in models],
    }


def build_opencode_cmd(
    model: str,
    prompt: str,
    session_id: str | None = None,
    images: list[str] | None = None,
) -> list[str]:
    chosen = model if (model and "/" in model) else "opencode-go/deepseek-v4-pro"
    cmd = [OPENCODE_BIN, "run", "--format", "json", "--auto", "--model", chosen]
    if session_id:
        cmd += ["--session", session_id]
    for img in (images or [])[:4]:
        if img and Path(img).is_file():
            cmd += ["--file", str(img)]
    cmd.append(prompt)
    return cmd


def parse_opencode_event(ev: dict[str, Any]) -> dict[str, Any]:
    """Normalize a JSONL event from `opencode run --format json` into Swarm slot events."""
    etype = str(ev.get("type") or "")
    part = ev.get("part") if isinstance(ev.get("part"), dict) else {}
    sid = ev.get("sessionID") or part.get("sessionID") or ""

    out: dict[str, Any] = {"session_id": sid, "kind": "", "text": "", "usage": None}

    if etype == "text":
        txt = str(part.get("text") or ev.get("text") or "")
        if txt:
            out["kind"] = "assistant"
            out["text"] = txt
    elif etype in ("reasoning", "thinking"):
        txt = str(part.get("text") or "")
        if txt:
            out["kind"] = "tool"
            out["text"] = f"Razonando: {txt[:160]}"
    elif etype in ("tool_use", "tool"):
        tool_name = str(part.get("tool") or part.get("name") or ev.get("tool") or "tool")
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        title = str(state.get("title") or state.get("status") or "")
        out["kind"] = "tool"
        out["text"] = f"{tool_name}: {title}".strip(": ")
    elif etype == "step_finish":
        tokens = part.get("tokens") if isinstance(part.get("tokens"), dict) else {}
        if tokens:
            out["usage"] = {
                "input_tokens": int(tokens.get("input") or 0) + int((tokens.get("cache") or {}).get("read") or 0),
                "output_tokens": int(tokens.get("output") or 0),
            }
    elif etype == "error":
        err = ev.get("error") or part.get("error") or ev.get("message") or "Error de OpenCode"
        if isinstance(err, dict):
            err = err.get("message") or err.get("name") or str(err)
        out["kind"] = "stderr"
        out["text"] = str(err)
    return out
