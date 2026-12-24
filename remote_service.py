"""User-reviewed SSH maintenance from the Swarm server. No credentials in HTTP."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import ipaddress
import os
import re
import secrets
import shlex
import signal
import time
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field, field_validator

import agent_registry
import remote_minions

SSH = "/usr/bin/ssh"
LIMIT = 64 * 1024
DIAGNOSTICS = {
    "linux": "printf '\\n--- Sistema ---\\n'; uname -a; printf '\\n--- Usuario ---\\n'; id; printf '\\n--- Actividad ---\\n'; uptime; printf '\\n--- Disco ---\\n'; df -h; printf '\\n--- Memoria ---\\n'; free -m; printf '\\n--- Servicios con fallo ---\\n'; systemctl --failed --no-pager",
    "windows": "$ErrorActionPreference='Stop'; '--- Sistema ---'; Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,LastBootUpTime,FreePhysicalMemory,TotalVisibleMemorySize | Format-List; '--- Usuario ---'; whoami; '--- Discos ---'; Get-CimInstance Win32_LogicalDisk -Filter \"DriveType=3\" | Select-Object DeviceID,Size,FreeSpace | Format-Table; '--- Servicios automáticos detenidos ---'; Get-Service | Where-Object {$_.StartType -eq 'Automatic' -and $_.Status -ne 'Running'} | Select-Object Name,Status | Format-Table",
}


class Host(BaseModel):
    model_config = {"strict": True, "extra": "forbid", "str_strip_whitespace": True}
    name: str = Field(min_length=1, max_length=80)
    host: str = Field(min_length=1, max_length=253)
    user: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}\$?$")
    port: int = Field(default=22, ge=1, le=65535)
    system: Literal["linux", "windows"]
    identity: str = Field(default="", max_length=512)

    @field_validator("host")
    @classmethod
    def hostname(cls, value):
        try:
            ipaddress.ip_address(value)
            return value
        except ValueError:
            if re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", value):
                return value
        raise ValueError(
            "Indica una IP o un nombre de equipo, sin usuario ni opciones."
        )

    @field_validator("identity")
    @classmethod
    def identity_path(cls, value):
        if value and (
            not value.startswith(("/", "~/")) or any(ord(c) < 32 for c in value)
        ):
            raise ValueError(
                "Indica la ruta de una clave existente en la PC que ejecuta Swarm."
            )
        return value


class Job(BaseModel):
    model_config = {"strict": True, "extra": "forbid"}
    action: Literal["diagnose", "command"] = "diagnose"
    script: str = Field(default="", max_length=16000)
    agent_id: agent_registry.AgentId | None = None
    issue: str = Field(default="", max_length=3000)

    @field_validator("script")
    @classmethod
    def script_text(cls, value):
        if "\x00" in value:
            raise ValueError("Orden no válida.")
        return value


class Approval(BaseModel):
    model_config = {"strict": True, "extra": "forbid"}
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


def command(host, script, batch=True):
    argv = [
        SSH,
        "-F",
        "none",
        "-T",
        "-a",
        "-x",
        "-o",
        "ClearAllForwardings=yes",
        "-o",
        "PermitLocalCommand=no",
        "-o",
        "ControlMaster=no",
        "-o",
        "ControlPath=none",
        "-o",
        "StrictHostKeyChecking=yes" if batch else "StrictHostKeyChecking=ask",
        "-o",
        "ConnectTimeout=10",
        "-o",
        "ServerAliveInterval=10",
        "-o",
        "ServerAliveCountMax=2",
    ]
    if batch:
        argv += ["-o", "BatchMode=yes", "-o", "NumberOfPasswordPrompts=0"]
    if host["identity"]:
        argv += [
            "-o",
            "IdentitiesOnly=yes",
            "-i",
            str(Path(host["identity"]).expanduser()),
        ]
    argv += ["-p", str(host["port"]), "-l", host["user"], host["host"]]
    if script:
        if host["system"] == "windows":
            # EncodedCommand avoids quoting differences in the Windows SSH default shell.
            encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
            argv += [
                "powershell.exe -NoLogo -NoProfile -NonInteractive -EncodedCommand "
                + encoded
            ]
        else:
            argv += ["sh -c " + shlex.quote(script)]
    return argv


async def run(argv, timeout=60):
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
        env={
            k: v
            for k, v in os.environ.items()
            if k not in ("SSH_ASKPASS", "SSH_ASKPASS_REQUIRE", "DISPLAY")
        },
    )

    async def collect(stream):
        data = bytearray()
        truncated = False
        while chunk := await stream.read(8192):
            free = max(0, LIMIT - len(data))
            data.extend(chunk[:free])
            truncated |= len(chunk) > free
        return data.decode("utf-8", errors="replace"), truncated

    readers = [asyncio.create_task(collect(s)) for s in (proc.stdout, proc.stderr)]
    timed_out = False
    try:
        try:
            await asyncio.wait_for(proc.wait(), timeout=timeout)
        except TimeoutError:
            timed_out = True
        finally:
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                await proc.wait()
        outputs = await asyncio.wait_for(asyncio.gather(*readers), timeout=5)
        return {
            "exit_code": proc.returncode,
            "stdout": outputs[0][0],
            "stderr": outputs[1][0],
            "truncated": any(x[1] for x in outputs),
            "timed_out": timed_out,
            "notice": "Se cerró la conexión por tiempo. La orden remota podría seguir activa. Comprueba su estado antes de repetirla."
            if timed_out
            else "",
        }
    finally:
        for task in readers:
            if not task.done():
                task.cancel()
        await asyncio.gather(*readers, return_exceptions=True)


def register(app, hub, save_config, owner):
    pending = {}
    busy = set()
    running = set()

    def hosts():
        return hub.config.get("remote_hosts", [])

    def find(sid):
        item = next((h for h in hosts() if h["id"] == sid), None)
        if item is None:
            raise HTTPException(404, "Equipo desconocido.")
        return item

    def persist(items):
        save_config({**hub.config, "remote_hosts": items})
        hub.config["remote_hosts"] = items

    async def close():
        for task in list(running):
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)

    hub.close_remote = close

    @app.get("/api/remote")
    async def listing(request: Request):
        owner(request)
        return {"hosts": hosts(), "agents": remote_minions.choices(hub)}

    @app.post("/api/remote")
    async def create(req: Host, request: Request):
        owner(request)
        if len(hosts()) >= 100:
            raise HTTPException(409, "El registro ya contiene 100 equipos.")
        item = {**req.model_dump(), "id": secrets.token_hex(16)}
        persist([*hosts(), item])
        return item

    @app.delete("/api/remote/{sid}")
    async def remove(sid: str, request: Request):
        owner(request)
        find(sid)
        if sid in busy:
            raise HTTPException(
                409, "Espera a que termine la operación de este equipo."
            )
        persist([h for h in hosts() if h["id"] != sid])
        return {"ok": True}

    @app.post("/api/remote/{sid}/plan")
    async def plan(sid: str, req: Job, request: Request):
        who = owner(request)
        host = find(sid)
        for key, row in list(pending.items()):
            if row["expires"] < time.monotonic():
                pending.pop(key)
        if len(pending) >= 128:
            raise HTTPException(
                409, "Hay demasiadas órdenes pendientes. Espera cinco minutos."
            )
        if req.agent_id is not None:
            if req.action != "diagnose":
                raise HTTPException(
                    422, "El minion analiza primero el diagnóstico del equipo."
                )
            if not req.issue.strip():
                raise HTTPException(422, "Describe el problema para el minion.")
            binding = await remote_minions.ready(hub, req.agent_id)
        else:
            binding = None
        if find(sid) != host:
            raise HTTPException(409, "Cambió el equipo durante la comprobación.")
        script = (
            DIAGNOSTICS[host["system"]]
            if req.action == "diagnose"
            else req.script.strip()
        )
        if not script:
            raise HTTPException(422, "Escribe la orden que quieres revisar.")
        token = secrets.token_urlsafe(32)
        pending[token] = {
            "owner": who,
            "host": dict(host),
            "script": script,
            "expires": time.monotonic() + 300,
            "agent_id": req.agent_id,
            "binding": binding,
            "issue": req.issue.strip(),
            "kind": "diagnose" if req.action == "diagnose" else "command",
        }
        return {
            "token": token,
            "host": host,
            "script": script,
            "seconds": 300,
            "login_command": shlex.join(command(host, "", batch=False)),
            "agent_id": req.agent_id,
            "effect": (
                "Consultar sistema, disco, memoria y servicios. "
                + (
                    "El diagnóstico y la descripción se enviarán al minion elegido para proponer una reparación. Todavía no se harán cambios."
                    if req.agent_id
                    else ""
                )
            )
            if req.action == "diagnose"
            else "Ejecutar la orden tal como aparece, con los permisos del usuario remoto. Puede modificar o eliminar datos.",
        }

    @app.post("/api/remote/{sid}/execute")
    async def execute(sid: str, req: Approval, request: Request):
        who = owner(request)
        row = pending.get(req.token)
        if not row or row["owner"] != who or row["host"]["id"] != sid:
            raise HTTPException(
                409, "Esta aprobación no pertenece a la sesión o al equipo."
            )
        if row["expires"] < time.monotonic() or find(sid) != row["host"]:
            pending.pop(req.token, None)
            raise HTTPException(409, "La revisión expiró o cambió el equipo.")
        agent_id = row.get("agent_id")
        if agent_id is not None:
            if row["binding"] != remote_minions.fingerprint(hub, agent_id):
                pending.pop(req.token, None)
                raise HTTPException(
                    409, "Cambió la cuenta del minion. Solicita una propuesta nueva."
                )
            await remote_minions.ready(hub, agent_id)
            # Availability checks may yield. Recheck the single-use grant afterwards.
            if pending.get(req.token) is not row or row["expires"] < time.monotonic():
                raise HTTPException(409, "Esta autorización ya no está disponible.")
        if find(sid) != row["host"] or (
            agent_id is not None
            and row["binding"] != remote_minions.fingerprint(hub, agent_id)
        ):
            raise HTTPException(409, "Cambió el equipo o la cuenta del minion.")
        if sid in busy:
            raise HTTPException(409, "Ya hay una operación en este equipo.")
        pending.pop(req.token)
        busy.add(sid)
        task = asyncio.current_task()
        running.add(task)
        try:
            if row.get("kind") == "repair":
                results = []
                repair = row["repair"]
                steps = [
                    *repair["steps"],
                    {**repair["verification"], "verification": True},
                ]
                for step in steps:
                    if remote_minions.fingerprint(hub, agent_id) != row["binding"]:
                        return {
                            "host": row["host"]["name"],
                            "results": results,
                            "execution_status": "stopped",
                            "analysis_error": "La cuenta del minion cambió. No se ejecutaron más pasos.",
                        }
                    try:
                        outcome = await run(command(row["host"], step["script"]))
                    except (OSError, TimeoutError):
                        outcome = {
                            "exit_code": None,
                            "stdout": "",
                            "stderr": "No se pudo confirmar el resultado de esta orden.",
                            "timed_out": True,
                            "truncated": False,
                            "notice": "Comprueba el equipo antes de repetir la operación.",
                        }
                    results.append(
                        {
                            **outcome,
                            "title": step["title"],
                            "verification": step.get("verification", False),
                        }
                    )
                    if outcome["timed_out"] or outcome["exit_code"] != 0:
                        break
                final = {
                    "host": row["host"]["name"],
                    "results": results,
                    "execution_status": "completed"
                    if len(results) == len(steps)
                    and results[-1]["exit_code"] == 0
                    and not results[-1]["timed_out"]
                    else "stopped",
                }
                try:
                    if remote_minions.fingerprint(hub, agent_id) != row["binding"]:
                        raise ValueError("Cambió la cuenta.")
                    review = await remote_minions.evaluate(
                        hub,
                        agent_id,
                        row["host"]["system"],
                        row["issue"],
                        repair,
                        results,
                    )
                    final["evaluation"] = review.model_dump()
                    if final["execution_status"] != "completed" or any(
                        r.get("truncated") for r in results
                    ):
                        final["evaluation"]["status"] = "uncertain"
                except (ValueError, RuntimeError, TimeoutError, HTTPException, OSError):
                    final["analysis_error"] = (
                        "Las órdenes ya terminaron. No pude obtener la evaluación del minion. Revisa la salida antes de actuar."
                    )
                return final
            result = await run(command(row["host"], row["script"]))
            final = {**result, "host": row["host"]["name"]}
            if agent_id is not None:
                if result["exit_code"] != 0 or result["timed_out"]:
                    final["analysis_error"] = (
                        "El diagnóstico no terminó correctamente. No se envió al minion ni se propuso una reparación."
                    )
                    return final
                try:
                    if remote_minions.fingerprint(hub, agent_id) != row["binding"]:
                        raise ValueError("Cambió la cuenta.")
                    proposal = await remote_minions.propose(
                        hub, agent_id, row["host"]["system"], row["issue"], result
                    )
                    if (
                        find(sid) != row["host"]
                        or remote_minions.fingerprint(hub, agent_id) != row["binding"]
                    ):
                        raise ValueError("Cambió la cuenta o el equipo.")
                    final["proposal"] = proposal.model_dump()
                    if proposal.status == "repair":
                        new_token = secrets.token_urlsafe(32)
                        pending[new_token] = {
                            **row,
                            "kind": "repair",
                            "repair": proposal.model_dump(),
                            "expires": time.monotonic() + 300,
                        }
                        final["repair_token"] = new_token
                except (ValueError, RuntimeError, TimeoutError, HTTPException, OSError):
                    final["analysis_error"] = (
                        "Tengo el diagnóstico, pero no pude validar una propuesta del minion. No se ejecutó ninguna reparación. Puedes volver a revisar el diagnóstico."
                    )
            return final
        except OSError:
            raise HTTPException(
                503, "No se pudo iniciar OpenSSH en la PC que ejecuta Swarm."
            ) from None
        except TimeoutError:
            raise HTTPException(
                504,
                "Se perdió la confirmación SSH. Comprueba el equipo antes de repetir la orden.",
            ) from None
        finally:
            running.discard(task)
            busy.discard(sid)
