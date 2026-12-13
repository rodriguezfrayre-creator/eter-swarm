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


FAIRY_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "Lista archivos y carpetas dentro del proyecto actual (solo lectura).",
            "parameters": {
                "type": "object",
                "properties": {
                    "subdir": {"type": "string", "description": "Subcarpeta relativa opcional (vacío = raíz)."}
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Lee líneas específicas de un archivo de texto del proyecto actual.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Ruta relativa del archivo dentro del proyecto."},
                    "start_line": {"type": "integer", "description": "Línea inicial (1-based)."},
                    "end_line": {"type": "integer", "description": "Línea final (máx 140 líneas por lectura)."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep_code",
            "description": "Busca texto o símbolos en los archivos del proyecto actual (devuelve archivo:línea).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Texto o identificador a buscar."},
                    "subdir": {"type": "string", "description": "Subcarpeta relativa opcional."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "git_status_diff",
            "description": "Muestra git status --short y un resumen del git diff actual del repositorio.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_tests",
            "description": "Ejecuta pruebas seguras del proyecto (pytest o verificación de sintaxis) y devuelve el resultado.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Opcional: ruta relativa de test (ej: tests/test_phase4.py)."}
                },
            },
        },
    },
]


def _safe_resolve_inside(root: Path, rel: str) -> Path | None:
    try:
        r = root.resolve()
        cand = (r / (rel or "").lstrip("/")).resolve()
        if cand == r or r in cand.parents:
            return cand
        return None
    except OSError:
        return None


def execute_fairy_tool(name: str, args: dict[str, Any], cwd: str) -> str:
    """Execute one strictly read-only / safe-test local tool inside cwd."""
    import subprocess

    root = Path(cwd).expanduser()
    if not cwd or not root.is_dir():
        return "Error: directorio de proyecto no disponible."
    args = args if isinstance(args, dict) else {}
    ignore = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build"}

    if name == "list_files":
        target = _safe_resolve_inside(root, str(args.get("subdir") or ""))
        if not target or not target.is_dir():
            return "Carpeta no encontrada dentro del proyecto."
        items: list[str] = []
        for p in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            if p.name in ignore:
                continue
            items.append(f"{p.name}/" if p.is_dir() else p.name)
            if len(items) >= 80:
                break
        return "\n".join(items) if items else "(carpeta vacía)"

    if name == "read_file":
        target = _safe_resolve_inside(root, str(args.get("path") or ""))
        if not target or not target.is_file():
            return f"Archivo no encontrado: {args.get('path')}"
        if target.stat().st_size > 2 * 1024 * 1024:
            return "Archivo demasiado grande (>2MB)."
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        s_line = max(1, int(args.get("start_line") or 1))
        e_line = min(len(lines), int(args.get("end_line") or (s_line + 119)))
        if e_line - s_line > 150:
            e_line = s_line + 150
        numbered = [f"{i}: {lines[i - 1]}" for i in range(s_line, e_line + 1)]
        return f"Archivo: {target.relative_to(root.resolve())} (líneas {s_line}-{e_line} de {len(lines)})\n" + "\n".join(numbered)

    if name == "grep_code":
        q = str(args.get("query") or "").strip()
        if len(q) < 2:
            return "Query demasiado corta."
        target = _safe_resolve_inside(root, str(args.get("subdir") or ""))
        if not target or not target.exists():
            return "Subcarpeta inválida."
        ql = q.lower()
        hits: list[str] = []
        scanned = 0
        for p in target.rglob("*"):
            if any(part in ignore for part in p.parts):
                continue
            if not p.is_file() or p.stat().st_size > 512 * 1024:
                continue
            scanned += 1
            if scanned > 400:
                break
            try:
                txt = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if ql not in txt.lower():
                continue
            rel = p.relative_to(root.resolve())
            for idx, ln in enumerate(txt.splitlines(), start=1):
                if ql in ln.lower():
                    hits.append(f"{rel}:{idx}: {ln.strip()[:160]}")
                    if len(hits) >= 40:
                        return "\n".join(hits)
        return "\n".join(hits) if hits else f"Sin coincidencias para '{q}'."

    if name == "git_status_diff":
        try:
            st = subprocess.run(["git", "status", "--short"], cwd=str(root), capture_output=True, text=True, timeout=8)
            df = subprocess.run(["git", "diff", "--stat"], cwd=str(root), capture_output=True, text=True, timeout=8)
            out = f"git status:\n{st.stdout.strip() or '(limpio)'}\n\ngit diff --stat:\n{df.stdout.strip() or '(sin diff)'}"
            return out[:4500]
        except Exception as exc:
            return f"Error git: {exc}"

    if name == "run_tests":
        venv_pytest = root / ".venv" / "bin" / "pytest"
        cmd = [str(venv_pytest) if venv_pytest.exists() else "pytest", "-q"]
        t_arg = str(args.get("target") or "").strip()
        if t_arg:
            resolved = _safe_resolve_inside(root, t_arg)
            if not resolved or not resolved.exists():
                return f"Test objetivo inválido: {t_arg}"
            cmd.append(str(resolved.relative_to(root.resolve())))
        try:
            proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, timeout=25)
            combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            return f"exit={proc.returncode}\n{combined[-3500:]}"
        except Exception as exc:
            return f"Error ejecutando pytest: {exc}"

    return f"Herramienta desconocida: {name}"


def stream_ollama_chat(
    model: str,
    prompt: str,
    system_prompt: str = "",
    cwd: str = "",
    num_ctx: int = 6144,
    think: bool = False,
    images: list[str] | None = None,
    history: list[dict[str, str]] | None = None,
    enable_tools: bool = False,
    on_status=None,
):
    """Generator yielding (chunk_text, final_usage_dict_or_none) from Ollama /api/chat with multi-turn, selective think, vision, and reliable local tool calling."""
    import base64

    sys_msg = system_prompt or (
        "Eres UNIT-06 · Fairy Local, un agente técnico local rápido corriendo en Ollama (RTX 3050) "
        "bajo el Supervisor dentro de .eter Swarm. Responde en español, directo, verificado y sin inventar datos."
    )
    if cwd:
        sys_msg += f"\nDirectorio actual del proyecto: {cwd}"
    if enable_tools and cwd:
        sys_msg += (
            "\nTienes herramientas locales de solo lectura (list_files, read_file, grep_code, git_status_diff, run_tests). "
            "Úsalas SIEMPRE antes de afirmar si un archivo existe, cómo funciona una función o si pasan las pruebas."
        )

    messages: list[dict[str, Any]] = [{"role": "system", "content": sys_msg}]
    for h in (history or [])[-8:]:
        role = h.get("role")
        content = (h.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content[:1800]})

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
    messages.append(user_msg)

    total_in = 0
    total_out = 0
    temp = 0.35 if (think or enable_tools) else 0.55

    # Phase 1: Reliable non-streaming tool-calling rounds (Ollama parses Qwen3.5 tool_calls deterministically with stream=False)
    if enable_tools and cwd:
        for _ in range(3):
            tool_payload: dict[str, Any] = {
                "model": model,
                "stream": False,
                "think": False,
                "keep_alive": "5m",
                "options": {"num_ctx": num_ctx, "temperature": 0.2},
                "tools": FAIRY_TOOLS_SCHEMA,
                "messages": messages,
            }
            req = urllib.request.Request(
                f"{OLLAMA_URL}/api/chat",
                data=json.dumps(tool_payload).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=180.0) as resp:
                obj = json.loads(resp.read().decode("utf-8", errors="replace"))
            total_in += int(obj.get("prompt_eval_count") or 0)
            total_out += int(obj.get("eval_count") or 0)
            msg = obj.get("message") or {}
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                direct_text = (msg.get("content") or "").strip()
                if direct_text:
                    yield direct_text, {"input_tokens": total_in, "output_tokens": total_out}
                    return
                break

            messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": tool_calls})
            for tc in tool_calls[:4]:
                fn = tc.get("function") or {}
                tname = str(fn.get("name") or "")
                targs = fn.get("arguments") or {}
                if isinstance(targs, str):
                    try:
                        targs = json.loads(targs)
                    except ValueError:
                        targs = {}
                if on_status:
                    on_status(f"Herramienta local: {tname}({json.dumps(targs, ensure_ascii=False)[:90]})")
                tool_out = execute_fairy_tool(tname, targs, cwd)
                messages.append({"role": "tool", "name": tname, "content": tool_out[:5000]})

    # Phase 2: Stream final grounded response (with selective think=True in reflect/deep)
    payload: dict[str, Any] = {
        "model": model,
        "stream": True,
        "think": think,
        "keep_alive": "5m",
        "options": {"num_ctx": num_ctx, "temperature": temp},
        "messages": messages,
    }
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    announced_think = False
    with urllib.request.urlopen(req, timeout=240.0) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            obj = json.loads(line)
            msg = obj.get("message") or {}
            if msg.get("thinking") and not announced_think:
                announced_think = True
                if on_status:
                    on_status("Fairy razonando internamente (think=on)...")
            piece = msg.get("content") or ""
            if piece:
                yield piece, None
            if obj.get("done"):
                total_in += int(obj.get("prompt_eval_count") or 0)
                total_out += int(obj.get("eval_count") or 0)
                yield "", {"input_tokens": total_in, "output_tokens": total_out}
                return
