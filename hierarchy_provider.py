"""One isolated provider turn per role. The orchestrator owns all conversation state."""
from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import sys
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

import mission_guard
import opencode_ops
import prompt_economy
import swarm_browser
import usage_meter
import worker_tools

THINK_TIMEOUT = 300
WORK_TIMEOUT = 1800
START_TIMEOUT = 120
POLL_SECONDS = 1.0
BWRAP = Path("/usr/bin/bwrap")


class CapacityBeforeStart(RuntimeError):
    """A capacity rejection was the only outcome before any CLI item."""


def _startup(stream):
    # pread avoids moving the offset shared with the running child. Unknown,
    # incomplete or excessive logs must never authorize replay of a worker.
    raw = os.pread(stream.fileno(), 65537, 0)
    if len(raw) > 65536:
        return "active"
    rejected = False
    for line in raw.splitlines():
        if (b" WARN codex_core::responses_retry: retrying response stream " in line
                and line.endswith(b'error_kind="server_overloaded"') and not line.startswith(b"{")):
            # Some CLI releases emit this warning alongside the JSON event.
            # The warning alone is not sufficient to authorize a retry.
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            return "active"
        kind = event.get("type") if isinstance(event, dict) else None
        if kind in ("thread.started", "turn.started"):
            continue
        if kind in ("error", "turn.failed"):
            detail = event.get("error") or event
            if isinstance(detail, dict) and "at capacity" in str(detail.get("message", "")).lower():
                rejected = True
                continue
        return "active"
    return "rejected" if rejected else "starting"


async def _codex_turn(proc, stream, payload, label):
    # Only the initial handshake gets a short deadline. Active work retains
    # the full execution budget, including long commands and test suites.
    start = asyncio.get_running_loop().time()
    task = asyncio.create_task(proc.communicate(payload))
    try:
        while True:
            await asyncio.wait([task], timeout=POLL_SECONDS)
            stage = _startup(stream)
            if stage == "rejected":
                if not task.done():
                    await _stop_group(proc)
                    await task
                if _startup(stream) == "rejected":
                    raise CapacityBeforeStart(f"{label} · Modelo saturado antes de iniciar la tarea.")
                raise RuntimeError(f"{label} · El turno se interrumpió. Comprueba los cambios antes de reintentar.")
            if stage == "active" or task.done():
                await task
                return
            if asyncio.get_running_loop().time() - start >= START_TIMEOUT:
                raise RuntimeError(f"{label} · Sin respuesta inicial durante {START_TIMEOUT} s. Comprueba la conexión y el modelo.")
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def _stop_group(proc: asyncio.subprocess.Process) -> None:
    """Stop CLI children too, even if their parent exits before them."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        await asyncio.wait_for(proc.wait(), timeout=2)
    except (ProcessLookupError, TimeoutError):
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    await proc.wait()


def _codex_output_schema(schema: dict) -> dict:
    """Sanitize a JSON Schema for Codex / OpenAI Responses API strict mode.

    OpenAI Responses API rejects top-level combinators (anyOf/oneOf/allOf/not/enum)
    on root object schemas with 400 invalid_json_schema. Cross-field invariants
    (e.g. Result.complete) are still enforced by Pydantic in hierarchy.parse().
    """
    cleaned = prompt_economy.schema_without_titles(schema)
    if isinstance(cleaned, dict) and cleaned.get("type") == "object":
        return {k: v for k, v in cleaned.items() if k not in ("anyOf", "oneOf", "allOf", "not", "enum")}
    return cleaned


def failure(label, diagnostic):
    # Map provider errors to fixed messages. Never send raw stdout/stderr to the browser.
    text = diagnostic.lower()
    for markers, reason in [
        (("web search cancelled",), "la búsqueda web se canceló antes de obtener resultados"),
        (("invalid_json_schema", "invalid schema for response_format"), "esquema de respuesta incompatible con el proveedor"),
        (("insufficient_quota", "rate limit", "usage limit", "credits", "quota exceeded", "429"), "cuota o créditos agotados"),
        (("not logged in", "unauthorized", "authentication", "401", "token expired"), "sesión ausente o caducada"),
        (("model_not_found", "model is not supported", "invalid model"), "modelo incompatible con la cuenta"),
        (("at capacity",), "el modelo está saturado. Prueba con otro modelo"),
        (("read-only file system","sandbox denied"), "escritura bloqueada por el entorno. Comprueba la ruta y el permiso del plan"),
        (("permission denied","eacces"), "el sistema denegó el acceso a la carpeta"),
        (("no space left", "enospc"), "sin espacio disponible"),
        (("command not found", "executable doesn't exist"), "falta una herramienta del entorno"),
        (("connection refused", "timed out", "network unreachable"), "fallo de conexión"),
    ]:
        if any(marker in text for marker in markers):
            return RuntimeError(f"{label} · {reason}.")
    return RuntimeError(f"{label} no pudo completar el turno. Revisa el modelo y la sesión.")


def _extract_oc_json(text: str) -> str | None:
    """Extract the final JSON object from an OpenCode stream when narration or fences wrap it."""
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            if isinstance(json.loads(stripped), dict):
                return stripped
        except ValueError:
            pass
    # 1. Try the last fenced ```json / ``` block
    fenced = re.findall(r"```(?:json)?\s*\r?\n(.*?)\r?\n?```", text, flags=re.DOTALL | re.IGNORECASE)
    for block in reversed(fenced):
        cand = block.strip()
        if cand.startswith("{"):
            try:
                if isinstance(json.loads(cand), dict):
                    return cand
            except ValueError:
                pass
    # 2. Scan backwards for the last balanced JSON object containing a contract key
    decoder = json.JSONDecoder()
    pos = len(text)
    while True:
        idx = text.rfind("{", 0, pos)
        if idx < 0:
            return None
        try:
            obj, end = decoder.raw_decode(text, idx)
            if (
                isinstance(obj, dict)
                and ({"status", "summary"} <= obj.keys() or {"plan_id", "tasks"} <= obj.keys())
                and not text[end:].strip().strip("`")
            ):
                return text[idx:end].strip()
        except ValueError:
            pass
        pos = idx


def oc_response(lines, label, *, recover_web=False):
    web_failed = False
    unsafe = False
    answers = []
    size = 0
    for line in lines.splitlines() if isinstance(lines, str) else lines:
        try:
            obj = json.loads(line)
        except ValueError:
            unsafe = True
            continue
        if not isinstance(obj, dict):
            unsafe = True
            continue
        if recover_web and obj.get("type") in ("tool", "tool_use"):
            part = obj.get("part") or {}
            state = part.get("state", {}) if isinstance(part, dict) else {}
            if not isinstance(state, dict) or state.get("status") not in ("completed", "error"):
                unsafe = True
            elif state["status"] == "error":
                if part.get("tool") in ("websearch", "webfetch", "eterweb_search", "eterweb_open"):
                    web_failed = True
                    answers.clear()
                else:
                    unsafe = True
        event = opencode_ops.parse_opencode_event(obj)
        if event["kind"] == "stderr":
            raise failure(label, event["text"])
        if event["kind"] == "assistant":
            size += len(event["text"])
            if size > 2_000_000:
                raise RuntimeError("La respuesta de OpenCode supera el límite.")
            answers.append(event["text"])
    if recover_web and (unsafe or not web_failed):
        return ""
    answer = "".join(answers).strip()
    if answers and answers[-1].strip().startswith(("{", "```")):
        answer = answers[-1].strip()
    if answer.startswith(("```json\n", "```\n")) and answer.endswith("```"):
        answer = answer.split("\n", 1)[1][:-3].strip()
    if not recover_web:
        extracted = _extract_oc_json("".join(answers))
        if extracted:
            answer = extracted
    if recover_web and answer:
        return answer + "\n\n*Aviso de .eter Swarm · Falló una consulta web. La respuesta puede estar incompleta.*"
    return answer


def _read_oc_response(path, label, recover_web=False):
    # Keep individual tool events bounded even when the total log is large.
    limit = 16 * 1024 * 1024
    with path.open("rb") as stream:
        def events():
            while line := stream.readline(limit + 1):
                if len(line) > limit:
                    raise RuntimeError("Un evento de OpenCode supera el límite.")
                yield line
        return oc_response(events(), label, recover_web=recover_web)


def oc_terminal_available():
    return (BWRAP.is_file() and os.access(BWRAP, os.X_OK)
            and (worker_tools.STUDIO / "tools/workspace_exec.py").is_file())


def oc_config(project, writable, network):
    config = {"permission": oc_permissions(writable)}
    # The local terminal is available for any approved editable worker; the
    # network flag only decides whether bubblewrap keeps or drops the network.
    if writable and oc_terminal_available():
        config["permission"].update({"workspace*":"allow","mcp__workspace__*":"allow","execute":"allow","mcp":"allow"})
        config["mcp"] = {"workspace":{"type":"local","enabled":True,"timeout":190000,
            "command":[sys.executable,"-I",str(worker_tools.STUDIO/"tools/workspace_exec.py"),
                       str(project),"network" if network else "none"]}}
    return config


def oc_permissions(writable):
    # Deny shell, other agents and paths outside the selected project, even for edits.
    permission = {"*":"deny", "read":"allow", "glob":"allow", "grep":"allow",
                  "list":"allow", "external_directory":"deny"}
    if writable:
        permission.update(edit="allow", write="allow", apply_patch="allow")
    return permission


async def invoke(*, slot: dict, system: str, payload: str, schema: dict | None,
                 cwd: str, worker: bool, allow_write: bool, images: list[str], allow_network: bool = False,
                 mission_files: list[dict] | None = None, planning_images: list[dict] | None = None, web_chat: bool=False,
                 audit=None) -> str:
    """Never resume a slot thread, inject project/chat history or forward CLI logs."""
    oc = slot.get("provider") == "opencode"
    if web_chat and (worker or allow_write or allow_network or mission_files):
        raise RuntimeError("Chat web solo admite lectura.")
    if oc and not worker and not web_chat and slot.get("connector")!="opencode":
        raise RuntimeError("OpenCode solo participa como Worker.")
    if not oc and (slot.get("provider", "codex") != "codex" or not slot.get("_profile") or not slot.get("_bin")):
        raise RuntimeError("Falta configurar el perfil de Codex.")
    label = slot.get("code") or ("OpenCode" if oc else "Codex")
    with TemporaryDirectory(prefix="swarm-turn-") as tmp:
        root = Path(tmp)
        project = Path(cwd).resolve() if worker else root
        writable = worker and allow_write and slot.get("sandbox") == "workspace-write"
        sandbox = "workspace-write" if writable else "read-only"
        browser = bool(writable and allow_network and slot.get("connector") in ("codex","opencode"))
        result = root / "answer.txt"
        if mission_files:
            system += "\nLos adjuntos de la misión están disponibles en las rutas del campo attachments."
        env = {k: v for k, v in os.environ.items() if not k.startswith("CODEX_")}
        env.update(PWD=str(project), NO_COLOR="1")
        if worker:
            env = worker_tools.environment(project, env)
        if oc:
            model = opencode_ops.go_model(slot)
            if slot.get("_variant"):
                model += "#" + slot["_variant"]
            cmd = [opencode_ops.OPENCODE_BIN, "run", "--standalone", "--format", "json", "--model", model]
            config = oc_config(project, writable, allow_network)
            if browser:
                config.setdefault("mcp",{})["eterweb"]={"type":"local", "enabled":True, "command":swarm_browser.COMMAND, "timeout":40000}
                config["permission"].update({"eterweb*":"allow","mcp__eterweb__*":"allow"})
            if not worker:
                # The public browser is brokered by Swarm. No interactive provider picker.
                config={"permission":{"*":"deny"}}
                env.pop("OPENCODE_ENABLE_EXA", None)
            for key in ("OPENCODE_PERMISSION", "OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR"):
                env.pop(key, None)
            env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
            env["OPENCODE_DISABLE_PROJECT_CONFIG"] = "true"
            env["OPENCODE_DISABLE_CLAUDE_CODE"] = "true"
            if "workspace" in config.get("mcp", {}):
                system += "\nUsa execute para llamar a la herramienta MCP exec de workspace, descubre el nombre con search si es necesario. Comandos solo dentro de la carpeta aprobada."
            if worker:
                system += ("\nUsa solo las herramientas concedidas para el proyecto. Responde solo el objeto JSON, "
                       "sin Markdown. Para DONE incluye summary de una línea, output como string no vacío y error_detail null.")
        else:
            env["CODEX_HOME"] = slot["_profile"]
            cmd = [
                slot["_bin"], "exec", "-C", str(project), "-s", sandbox,
                "--ephemeral", "--ignore-user-config", "--skip-git-repo-check", "--json",
                "-o", str(result), "-c", "approval_policy=\"never\"", "-c", ('web_search="live"' if web_chat or browser else 'web_search="disabled"'),
                "-c", (swarm_browser.codex_config() if web_chat or browser else "mcp_servers={}"), "-c", "project_doc_max_bytes=0",
                "-c", "developer_instructions=" + json.dumps(system, ensure_ascii=False),
            ]
            if worker:
                # Codex may filter inherited environment variables before shell calls.
                for key in ("PATH", "NODE_PATH", "PLAYWRIGHT_BROWSERS_PATH", "VIRTUAL_ENV"):
                    if key in env:
                        cmd.extend(["-c", f"shell_environment_policy.set.{key}=" + json.dumps(env[key])])
            if writable and allow_network:
                cmd.extend(["-c", "sandbox_workspace_write.network_access=true"])
            disabled = ["multi_agent", "multi_agent_v2", "plugins", "hooks", "memories", "apps", "shell_snapshot"]
            if not worker:
                disabled.extend(["shell_tool", "unified_exec"])
            for feature in disabled:
                cmd.extend(["--disable", feature])
            if slot.get("model"):
                cmd.extend(["-m", slot["model"]])
            if slot.get("effort"):
                cmd.extend(["-c", "model_reasoning_effort=" + json.dumps(slot["effort"])])
            if schema is not None:
                path = root / "response.json"
                path.write_text(json.dumps(_codex_output_schema(schema), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                cmd.extend(["--output-schema", str(path)])
        if mission_files:
            data = json.loads(payload)
            data["attachments"] = []
            for attachment in mission_files:
                suffix = Path(attachment["name"]).suffix.lower()
                path = root / (attachment["id"] + suffix)
                path.write_bytes(attachment["content"])
                path.chmod(0o400)
                data["attachments"].append({
                    "id": attachment["id"], "name": attachment["name"], "mission_id": attachment["mission_id"],
                    "media_type": attachment["media_type"], "path": str(path),
                })
            payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        if planning_images:
            images = list(images)
            for image in planning_images:
                path = root / (image["id"] + Path(image["name"]).suffix.lower())
                path.write_bytes(image["content"])
                images.append(str(path))
        if not worker or oc:
            for image in images:
                cmd.extend(["--file" if oc else "-i", str(image)])
        if oc:
            payload = system + "\n" + payload
        else:
            cmd.append("-")
        if worker and audit is not None:
            mcp = oc and "workspace" in config.get("mcp", {})
            audit.start(payload, model if oc else slot.get("model") or "Auto",
                        writable, writable and allow_network, mcp if oc else True, mcp)
        try:
            with (
                (root / "events").open("w+b") as stream,
                (root / "stderr").open("w+b") as errors,
                audit.streams(stream, errors) if audit is not None else nullcontext(),
                usage_meter.capture(stream, "opencode" if oc else "codex",
                                    model if oc else slot.get("model"), slot.get("_variant") if oc else slot.get("effort"),
                                    system, payload, len(images)),
            ):
                launch = asyncio.create_task(asyncio.create_subprocess_exec(
                    *cmd, cwd=str(project), env=env, start_new_session=True,
                    stdin=asyncio.subprocess.PIPE, stdout=stream, stderr=errors,
                ))
                try:
                    proc = await asyncio.shield(launch)
                except asyncio.CancelledError:
                    # The OS may have started the process before asyncio returned its handle.
                    proc = await launch
                    await _stop_group(proc)
                    if audit is not None:
                        audit.code = proc.returncode
                    raise
                try:
                    async with asyncio.timeout(WORK_TIMEOUT if worker else THINK_TIMEOUT):
                        operation=(proc.communicate(payload.encode("utf-8")) if oc else
                                   _codex_turn(proc,stream,payload.encode("utf-8"),label))
                        if worker:
                            await mission_guard.watch(operation,stream)
                        else:
                            await operation
                finally:
                    # A CLI can exit before its MCP server or other descendants.
                    await _stop_group(proc)
                    if audit is not None:
                        audit.code = proc.returncode
                if proc.returncode:
                    if oc and web_chat and proc.returncode == 1 and not errors.tell():
                        # Only recover a final text after a secondary web error. Never retry
                        # or treat provider errors, crashes, cancelled jobs or workers as success.
                        recovered = await asyncio.to_thread(_read_oc_response, root / "events", label, True)
                        if recovered:
                            return recovered
                    stream.seek(max(0, stream.tell() - 2_000_000))
                    diagnostic = stream.read().decode(errors="replace")
                    errors.seek(max(0, errors.tell() - 64_000))
                    diagnostic += errors.read().decode(errors="replace")
                    raise failure(label, diagnostic)
                if oc:
                    # Inspect the whole JSONL stream so a long tool log cannot hide an error.
                    text = await asyncio.to_thread(_read_oc_response, root / "events", label)
                else:
                    text = result.read_text(encoding="utf-8").strip() if result.is_file() else ""
                if not text:
                    raise RuntimeError("La unidad no devolvió una respuesta.")
        except TimeoutError:
            limit = WORK_TIMEOUT if worker else THINK_TIMEOUT
            reason = f"{label} · Se agotó el tiempo de respuesta ({limit} s)."
            if worker:
                reason += " Puede haber cambios parciales. Revisa antes de repetir."
            raise RuntimeError(reason) from None
        except (OSError, ValueError):
            raise RuntimeError("No se pudo ejecutar el proveedor en la carpeta del proyecto.") from None
        if not text:
            raise RuntimeError("La unidad no devolvió una respuesta.")
        return text
