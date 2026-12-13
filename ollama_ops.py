"""Ollama local LLM integration (UNIT-06 · Fairy Local) with RTX 3050 VRAM guard."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
GAME_MODE_STATE = Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/1000")) / "eter-modo-juego" / "state.json"


def is_game_mode_active() -> bool:
    try:
        if not GAME_MODE_STATE.exists():
            return False
        data = json.loads(GAME_MODE_STATE.read_text(encoding="utf-8"))
        owners = data.get("owners") or []
        active = [o for o in owners if o == "manual" or Path("/proc", str(o)).exists()]
        return bool(active)
    except (OSError, ValueError):
        return False


def _http_json(path: str, payload: dict[str, Any] | None = None, timeout: float = 4.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        f"{OLLAMA_URL}{path}",
        data=data,
        method="POST" if data is not None else "GET",
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def list_ollama_models() -> list[dict[str, Any]]:
    try:
        data = _http_json("/api/tags", timeout=2.5)
        out: list[dict[str, Any]] = []
        for m in data.get("models") or []:
            name = m.get("name")
            if not name:
                continue
            size_gb = round((m.get("size") or 0) / (1024**3), 1)
            out.append(
                {
                    "slug": name,
                    "display_name": f"{name} (Local {size_gb} GB)",
                    "description": "Modelo local Ollama en tu RTX 3050 · Cuota infinita ($0)",
                    "context_window": 32768,
                    "default_effort": "medium",
                    "efforts": ["low", "medium", "high"],
                }
            )
        return out
    except Exception:
        return []


def ollama_status() -> dict[str, Any]:
    models = list_ollama_models()
    gm = is_game_mode_active()
    if not models:
        return {
            "logged_in": False,
            "detail": "Ollama inactivo o sin modelos",
            "game_mode": gm,
            "models": [],
        }
    if gm:
        unload_loaded_models()
        return {
            "logged_in": True,
            "detail": "VRAM cedida a Modo Juego (RTX 3050)",
            "game_mode": True,
            "models": [m["slug"] for m in models],
        }
    return {
        "logged_in": True,
        "detail": f"Local RTX 3050 · {len(models)} modelo(s) · $0",
        "game_mode": False,
        "models": [m["slug"] for m in models],
    }


def unload_loaded_models() -> list[str]:
    unloaded: list[str] = []
    try:
        ps = _http_json("/api/ps", timeout=2.0)
        for m in ps.get("models") or []:
            name = m.get("name")
            if not name:
                continue
            try:
                _http_json("/api/generate", {"model": name, "prompt": "", "keep_alive": 0}, timeout=4.0)
                unloaded.append(name)
            except Exception:
                pass
    except Exception:
        pass
    return unloaded


def summarize_diff_and_commit(diff_text: str, model: str | None = None) -> dict[str, str]:
    """Use local Ollama ($0) to summarize a Git diff and suggest a conventional commit message."""
    if is_game_mode_active():
        unload_loaded_models()
        return {"summary": "Modo Juego activo: VRAM reservada para el juego.", "commit_message": ""}
    models = list_ollama_models()
    if not models:
        return {"summary": "Ollama no disponible.", "commit_message": ""}
    chosen = model or models[0]["slug"]
    snippet = (diff_text or "").strip()[:6000]
    if not snippet:
        return {"summary": "Sin cambios en el diff.", "commit_message": ""}
    prompt = (
        "Eres un asistente técnico conciso. Analiza el siguiente git diff y responde SOLO en JSON válido con dos claves:\n"
        '{"commit_message": "tipo(alcance): resumen imperativo <= 68 chars en español", "summary": "resumen en 2 frases claras"}\n\n'
        f"```diff\n{snippet}\n```"
    )
    try:
        res = _http_json(
            "/api/generate",
            {"model": chosen, "prompt": prompt, "stream": False, "format": "json", "keep_alive": "3m"},
            timeout=35.0,
        )
        raw = (res.get("response") or "").strip()
        parsed = json.loads(raw)
        return {
            "summary": str(parsed.get("summary") or "").strip(),
            "commit_message": str(parsed.get("commit_message") or "").strip(),
            "model": chosen,
        }
    except Exception as exc:
        return {"summary": f"No se pudo resumir en local ({exc})", "commit_message": "", "model": chosen}


def stream_ollama_chat(
    model: str,
    prompt: str,
    system_prompt: str = "",
    cwd: str = "",
    num_ctx: int = 8192,
    think: bool = False,
    images: list[str] | None = None,
):
    """Generator yielding (chunk_text, final_usage_dict_or_none) directly from Ollama /api/chat (multimodal ready)."""
    import base64
    from pathlib import Path

    sys_msg = system_prompt or (
        "Eres UNIT-06 · Fairy Local, un agente técnico local rápido corriendo en Ollama (RTX 3050) "
        "bajo el Supervisor dentro de .eter Swarm. Responde en español, directo y preciso."
    )
    if cwd:
        sys_msg += f"\nDirectorio actual del proyecto: {cwd}"

    user_msg: dict[str, Any] = {"role": "user", "content": prompt}
    if images:
        b64_imgs: list[str] = []
        for p_str in images[:3]:
            try:
                p = Path(p_str)
                if p.is_file() and p.stat().st_size <= 8 * 1024 * 1024:
                    b64_imgs.append(base64.b64encode(p.read_bytes()).decode("ascii"))
            except OSError:
                continue
        if b64_imgs:
            user_msg["images"] = b64_imgs

    payload = {
        "model": model,
        "stream": True,
        "think": think,
        "keep_alive": "5m",
        "options": {"num_ctx": num_ctx},
        "messages": [
            {"role": "system", "content": sys_msg},
            user_msg,
        ],
    }
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180.0) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            obj = json.loads(line)
            msg = obj.get("message") or {}
            piece = msg.get("content") or ""
            if obj.get("done"):
                usage = {
                    "input_tokens": int(obj.get("prompt_eval_count") or 0),
                    "output_tokens": int(obj.get("eval_count") or 0),
                }
                yield piece, usage
                break
            if piece:
                yield piece, None
