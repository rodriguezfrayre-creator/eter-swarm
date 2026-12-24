"""User-created personal assistants. No arbitrary executables, endpoints or mission access."""

from __future__ import annotations

import asyncio
import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Annotated, Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

import agent_tools
import chat_access
import hierarchy_provider
import swarm_browser

AgentId = (
    Literal[1, 2, 3, 4, 5, 7, 8]
    | Annotated[int, Field(strict=True, ge=9, le=2147483647)]
)
# Only these destinations may receive a key. No redirects or user-defined hosts.
HTTP = {
    "openai": ("api.openai.com", "/v1"),
    "openrouter": ("openrouter.ai", "/api/v1"),
    "ollama-local": (11434, "/v1"),
    "lmstudio": (1234, "/v1"),
}
CLOUD = {"openai", "openrouter"}
CLI = {"codex", "claude", "opencode"}


class Identity(BaseModel):
    model_config = {"strict": True, "extra": "forbid", "str_strip_whitespace": True}
    name: str = Field(min_length=1, max_length=80)
    handle: str = Field(pattern=r"^@?[a-zA-Z0-9_-]{1,64}$")
    role: str = Field(min_length=1, max_length=140)


class NewAgent(Identity):
    missions: bool = False
    connector: Literal[
        "codex",
        "claude",
        "opencode",
        "openai",
        "openrouter",
        "ollama-local",
        "lmstudio",
    ]
    model: str = Field(
        default="", max_length=160, pattern=r"^([a-zA-Z0-9][a-zA-Z0-9_.:/+-]*)?$"
    )


class Connection(BaseModel):
    model_config = {"strict": True, "extra": "forbid", "str_strip_whitespace": True}
    model: str = Field(max_length=160, pattern=r"^([a-zA-Z0-9][a-zA-Z0-9_.:/+-]*)?$")
    enabled: bool
    missions: bool = False


def agents(hub):
    return getattr(hub, "config", {}).get("agents", [])


def find(hub, sid):
    for item in agents(hub):
        if item["id"] == sid:
            return item
    raise HTTPException(404, "Agente desconocido.")


def check_handle(hub, value, sid=None):
    value = value.removeprefix("@").lower()
    entries = [*hub.config["slots"], chat_access.claude_identity(hub), *agents(hub)]
    supervisor = hub.config.get("branding", {}).get("supervisor_handle", "")
    if value == supervisor or any(
        x.get("handle") == value and x["id"] != sid for x in entries
    ):
        raise HTTPException(409, "Este alias ya está en uso.")
    return value


def key_file(hub, sid):
    return hub.agent_root / "keys" / f"{sid}.key"


def store_key(hub, sid, key):
    path = key_file(hub, sid)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(key.encode())
    os.replace(tmp.name, path)


def validate(connector, model, key, new=False):
    if connector in HTTP and not model:
        raise HTTPException(422, "Escribe el identificador del modelo.")
    if connector == "opencode" and model and not model.startswith("opencode-go/"):
        raise HTTPException(422, "El modelo debe empezar con opencode-go/.")
    if key and (connector not in CLOUD or not re.fullmatch(r"[!-~]{1,2048}", key)):
        raise HTTPException(422, "Clave no válida para este proveedor.")
    if new and connector in CLOUD and not key:
        raise HTTPException(422, "Falta la clave API.")


def exchange(connector, model, key, messages=None):
    host, prefix = HTTP[connector]
    conn = (
        http.client.HTTPSConnection(host, timeout=110 if messages else 12)
        if connector in CLOUD
        else http.client.HTTPConnection(
            "127.0.0.1", host, timeout=110 if messages else 12
        )
    )
    headers = {"Content-Type": "application/json"}
    if connector in CLOUD:
        headers["Authorization"] = "Bearer " + key
    try:
        if messages:
            body = json.dumps(
                {"model": model, "messages": messages, "stream": False}
            ).encode()
            conn.request("POST", prefix + "/chat/completions", body, headers)
        else:
            conn.request("GET", prefix + "/models", headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(
                f"El proveedor respondió HTTP {response.status}. Revisa la cuenta y el modelo."
            )
        result = json.loads(response.read(4_000_000))
        if not messages:
            return any(item.get("id") == model for item in result["data"])
        text = result["choices"][0]["message"]["content"]
        if not isinstance(text, str) or not text.strip():
            raise ValueError
        return text
    except (
        http.client.HTTPException,
        OSError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        ValueError,
    ):
        raise RuntimeError("No se obtuvo una respuesta válida del proveedor.") from None
    finally:
        conn.close()


def secret(hub, item):
    if item["connector"] not in CLOUD:
        return ""
    try:
        return key_file(hub, item["id"]).read_text().strip()
    except OSError:
        raise RuntimeError("Vuelve a configurar la clave API.") from None


def units(hub):
    for a in agents(hub):
        sid = a["id"]
        conn = a["connector"]
        verified = hub.agent_checks.get(sid)
        ready = (
            a["enabled"]
            and verified is not False
            and (conn not in CLOUD or key_file(hub, sid).is_file())
        )
        yield {
            **a,
            "provider": "personal",
            "personal": True,
            "sandbox": "workspace-write",
            "reserved": False,
            "accent": "#7971d9",
            "quota": {"available": False},
            "available_models": [],
            "runtime": {
                "status": "idle",
                "auth": {
                    "logged_in": ready and verified is True,
                    "checked": verified is not None,
                },
            },
            "access": {
                "terminal": conn == "codex"
                or (conn in CLI and hierarchy_provider.oc_terminal_available()),
                "write": True,
                "network": True,
                "per_mission": True,
            },
        }


async def available(hub, item):
    if not item["enabled"]:
        raise HTTPException(409, "Este agente está en pausa. Actívalo en Ajustes.")
    if item["connector"] in CLI:
        if not await hub.check_personal(item):
            raise HTTPException(
                409, "Conecta la cuenta del agente en Ajustes → Identidad y nombres."
            )
    elif item["connector"] in CLOUD and not key_file(hub, item["id"]).is_file():
        raise HTTPException(409, "Configura la clave del agente en Ajustes.")


def label(item):
    # Identity is displayed inside a plan. Keep permission markers separate.
    role = " · ".join(
        " ".join(str(item[key]).split()).replace(" · ", " / ")
        for key in ("code", "name", "role")
    )
    access = "archivos y web" if item["connector"] in HTTP else "CLI"
    return f"{role} · {item['connector']} · {access}"


async def candidates(hub, selected):
    """Personal accounts only join with explicit selection or account opt-in."""
    pool = [
        a
        for a in agents(hub)
        if a["enabled"] and (a["id"] == selected or a.get("missions"))
    ]
    guard = asyncio.Semaphore(4)

    async def eligible(a):
        if a["id"] == selected:
            return True
        if a["connector"] == "opencode" and hub.agent_busy():
            return False
        if a["id"] in hub.agent_checks:
            return hub.agent_checks[a["id"]] is True
        try:
            async with guard:
                return await asyncio.wait_for(hub.check_personal(a), timeout=14)
        except (HTTPException, OSError, RuntimeError, TimeoutError):
            return False

    ready = await asyncio.gather(*(eligible(a) for a in pool))
    return {
        a["id"]: label(a)
        for a, ok in zip(pool, ready, strict=True)
        if ok and a in agents(hub)
    }


def stamp(hub, flow):
    # Never include a key, account file or auth status in a plan or progress event.
    ids = {flow["leader_id"], flow.get("critic_id")}
    ids.update(flow["roles"][t["role"]] for t in flow["plan"]["tasks"])
    return {
        str(sid): find(hub, sid).get("revision", 0) for sid in ids if sid and sid >= 9
    }


def validate_assignment(hub, flow):
    current = stamp(hub, flow)
    if current != flow.get("personal_accounts", {}):
        raise RuntimeError("Cambió la cuenta de un agente. Prepara un plan nuevo.")
    for sid in current:
        item = find(hub, int(sid))
        if not item["enabled"] or (
            not item.get("missions") and item["id"] != flow["leader_id"]
        ):
            raise RuntimeError("El agente ya no participa en esta misión.")
        if flow.get("allow_admin") or flow.get("skill_install"):
            raise RuntimeError(
                "Las cuentas personales no ejecutan operaciones administrativas."
            )


async def turn(hub, sid, **opts):
    item = find(hub, sid)
    worker = bool(opts.get("worker"))
    chat = bool(opts.get("web_chat"))
    write = bool(opts.get("allow_write"))
    files = opts.get("mission_files") or []
    network = bool(opts.get("allow_network"))
    approved = opts.pop("approved_account", None)
    if (
        (worker and (chat or approved != item.get("revision", 0)))
        or (not worker and (write or network or files))
        or (network and not write)
    ):
        raise RuntimeError("Falta autorización para usar este agente en la misión.")
    if not item["enabled"]:
        raise RuntimeError("Agente en pausa.")
    if worker:
        agent_tools.project_path(opts.get("cwd", ""))
    conn = item["connector"]
    if conn == "opencode" and hub.agent_busy():
        raise RuntimeError("OpenCode está ocupado.")
    opts.pop("leader_options", None)
    record = opts.pop("route_record", None)
    if record is not None:
        record.update(
            agent_id=sid,
            model=item["model"] or "Auto",
            effort="",
            reason="Cuenta personal · " + conn,
        )
    web = chat or (worker and network)
    opts["system"] += chat_access.swarm_context(item, web=web)
    photos = list(opts.get("planning_images") or [])
    if files and conn != "codex":
        opts["payload"] = await asyncio.to_thread(
            agent_tools.document_payload, opts["payload"], files
        )
        photos.extend(f for f in files if f["media_type"].startswith("image/"))
        opts.pop("mission_files")
        opts["planning_images"] = photos
    if conn in HTTP:
        if opts.get("images"):
            raise RuntimeError("Adjunta las imágenes desde el compositor.")
        audit = opts.get("audit")
        if worker and audit:
            audit.start(opts["payload"], item["model"], write, network, False, False)
        key = secret(hub, item)

        async def send(messages):
            if find(hub, sid) != item:
                raise RuntimeError("La cuenta cambió durante el turno.")
            return await asyncio.to_thread(exchange, conn, item["model"], key, messages)

        answer = await agent_tools.interact(
            send,
            system=opts["system"],
            payload=opts["payload"],
            worker=worker,
            web=web,
            writable=write,
            cwd=opts.get("cwd"),
            schema=opts.get("schema"),
            images=photos,
        )
    elif conn == "claude":
        answer = await chat_access.claude_turn(
            mission_browser=worker and web,
            leader_options={"model": item["model"]} if item["model"] else None, **opts
        )
    else:
        slot = dict(
            item,
            provider=conn,
            sandbox="workspace-write" if write else "read-only",
            effort="",
        )
        if conn == "codex":
            slot.update(_profile=str(hub.agent_profile(sid)), _bin=hub.agent_codex)
            answer = await hierarchy_provider.invoke(slot=slot, **opts)
        elif chat:
            answer = await swarm_browser.opencode_chat(
                hierarchy_provider.invoke, slot=slot, **opts
            )
        else:
            if not worker and opts.get("schema"):
                opts["system"] += (
                    "\nDevuelve exclusivamente el JSON solicitado. Esquema: "
                    + json.dumps(opts["schema"], ensure_ascii=False)
                )
            answer = await hierarchy_provider.invoke(slot=slot, **opts)
    if item == find(hub, sid):
        hub.agent_checks[sid] = True
    return answer


def register(app, hub, save, root: Path, profile, codex, check_auth, busy):
    hub.agent_root = root / "personal"
    hub.agent_profile = profile
    hub.agent_codex = codex
    hub.agent_checks = {}
    hub.agent_busy = busy

    async def check(item):
        conn = item["connector"]
        if conn == "claude":
            ok = (await chat_access.claude_status())["connected"]
        elif conn in CLI:
            ok = (await asyncio.to_thread(check_auth, {**item, "provider": conn})).get(
                "logged_in", False
            )
            if conn == "opencode" and busy():
                raise HTTPException(
                    409, "OpenCode está ocupado. Reintenta en unos minutos."
                )
        else:
            ok = await asyncio.to_thread(
                exchange, conn, item["model"], secret(hub, item)
            )
        if find(hub, item["id"]) != item:
            raise HTTPException(409, "La cuenta cambió durante la comprobación.")
        hub.agent_checks[item["id"]] = bool(ok)
        return bool(ok)

    hub.check_personal = check

    async def publish():
        await hub.broadcast({"type": "state", "state": hub.snapshot()})

    async def commit(item, key=""):
        item = {**item, "revision": item.get("revision", 0) + 1}
        sid = item["id"]
        items = [item if a["id"] == sid else a for a in agents(hub)]
        new = item not in items
        if new:
            items.append(item)
        path = key_file(hub, sid)
        old = path.read_text() if key and path.exists() else ""
        if key:
            store_key(hub, sid, key)
        try:
            save({**hub.config, "agents": items})
        except OSError:
            if key:
                if old:
                    store_key(hub, sid, old)
                else:
                    path.unlink(missing_ok=True)
            raise HTTPException(500, "No se pudo guardar el agente.") from None
        hub.config["agents"] = items
        await publish()
        return {"ok": True, "slot": item}

    @app.post("/api/agents")
    async def create(req: NewAgent, request: Request):
        key = request.headers.get("x-agent-key", "").strip()
        validate(req.connector, req.model, key, True)
        sid = (
            max(
                [
                    8,
                    *(s["id"] for s in hub.config["slots"]),
                    *(s["id"] for s in agents(hub)),
                ]
            )
            + 1
        )
        item = {
            **req.model_dump(),
            "handle": check_handle(hub, req.handle),
            "id": sid,
            "code": f"UNIT-{sid:02}",
            "enabled": True,
        }
        return await commit(item, key)

    @app.patch("/api/agents/{sid}")
    async def rename(sid: int, req: Identity):
        item = find(hub, sid)
        return await commit(
            {**item, **req.model_dump(), "handle": check_handle(hub, req.handle, sid)}
        )

    @app.patch("/api/agents/{sid}/connection")
    async def configure(sid: int, req: Connection, request: Request):
        item = find(hub, sid)
        key = request.headers.get("x-agent-key", "").strip()
        validate(item["connector"], req.model, key)
        if key or req.model != item["model"]:
            hub.agent_checks.pop(sid, None)
        return await commit({**item, **req.model_dump()}, key)

    @app.post("/api/agents/{sid}/verify")
    async def verify(sid: int):
        item = find(hub, sid)
        try:
            ok = await check(item)
        except RuntimeError as exc:
            hub.agent_checks[sid] = False
            raise HTTPException(409, str(exc)) from None
        finally:
            await publish()
        return {"connected": ok}

    @app.post("/api/agents/{sid}/login")
    async def login(sid: int):
        if find(hub, sid)["connector"] != "codex":
            raise HTTPException(422, "Este proveedor no usa perfiles Codex.")
        folder = profile(sid)
        terminal = shutil.which("kitty")
        if not terminal or not Path(codex).is_file():
            raise HTTPException(
                409, f'En la PC ejecuta CODEX_HOME="{folder}" codex login'
            )
        await asyncio.to_thread(
            subprocess.Popen,
            [terminal, "--hold", "-e", codex, "login"],
            env={**os.environ, "CODEX_HOME": str(folder)},
        )
        return {"ok": True}
