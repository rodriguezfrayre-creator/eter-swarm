"""OpenCode Go CLI integration (UNIT-07 · Multi-model flat-rate subscription)."""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

OPENCODE_BIN = shutil.which("opencode") or str(Path.home() / ".opencode" / "bin" / "opencode")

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
