"""Single-use, browser-bound authorization for an existing reviewed operation.

Only a fixed-size OAEP envelope reaches Python. Linux processes connect directly
through an anonymous pipe. There is no HTTP parameter for an executable or argv.
"""
from __future__ import annotations

import asyncio
import base64
import os
import re
import secrets
import time
from collections import deque
from contextlib import asynccontextmanager, contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response

import admin_program

_origin_file = Path.home() / ".config/eter-swarm-web/host"
_owner = ContextVar("approved_browser", default=None)
_pending = None
_recent = deque()
TTL = 300
NULL = asyncio.subprocess.DEVNULL
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
OPENSSL = "/usr/bin/openssl"
SUDO = "/usr/bin/sudo"


@contextmanager
def browser(owner):
    token = _owner.set(owner)
    try:
        yield
    finally:
        _owner.reset(token)


async def _stop(proc):
    if proc is not None and proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()


async def _keytool(fd, args, output):
    proc = await asyncio.create_subprocess_exec(
        OPENSSL, *args, pass_fds=(fd,), cwd="/", env=ENV, stdin=NULL, stdout=output, stderr=NULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 12)
        if proc.returncode:
            raise OSError("No se pudo preparar la autorización móvil.")
        return out
    finally:
        await _stop(proc)


@dataclass
class Ticket:
    pid: str
    task: str
    owner: str
    argv: tuple
    handle: int
    public: str
    token: str
    deadline: float
    answer: asyncio.Future
    verified_uid: int | None = None
    program: admin_program.Program | None = None
    started: bool = False

    def valid(self):
        return not self.answer.done() and self.deadline > time.monotonic()

    def claim(self):
        if not self.valid():
            return False
        self.answer.set_result(None)
        return True


@asynccontextmanager
async def offer(pid, task, argv, *, program=None):
    global _pending
    if not _owner.get():
        yield None
        return
    # The coordinator serializes system tasks. No key or ticket survives a restart.
    if _pending is not None:
        raise RuntimeError("Hay una autorización pendiente.")
    fd = os.memfd_create("swarm-authorize", os.MFD_CLOEXEC)
    try:
        try:
            await _keytool(fd, ["genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072"], fd)
            der = await _keytool(fd, ["pkey", "-in", f"/proc/self/fd/{fd}", "-pubout",
                                      "-outform", "DER"], asyncio.subprocess.PIPE)
        except (OSError, TimeoutError):
            yield None
            return
        item = Ticket(pid, task, _owner.get(), tuple(argv), fd, base64.b64encode(der).decode(),
                      secrets.token_hex(32), time.monotonic() + TTL, asyncio.get_running_loop().create_future())
        if program:
            if program.argv != item.argv or program.task_id != task:
                raise RuntimeError("La orden cambió antes de la autorización.")
            item.program = program
        _pending = item
        try:
            yield item
        finally:
            item.answer.cancel()
            _pending = None
    finally:
        os.close(fd)


def pending(pid):
    return bool(_pending and _pending.pid == pid and _pending.valid())


def current(argv):
    item = _pending
    if item and item.owner == _owner.get() and tuple(argv) == item.argv:
        return item


async def authorize(item, envelope):
    """The sole plaintext channel is OpenSSL stdout to sudo stdin."""
    if not envelope or len(envelope) != 384 or item is not _pending or item.answer.result() != envelope:
        return 1
    if item.started or item.deadline <= time.monotonic() or item.owner != _owner.get():
        return 1
    item.started = True
    rfd, wfd = os.pipe2(os.O_CLOEXEC)
    decrypt = sudo = None
    try:
        decrypt = await asyncio.create_subprocess_exec(
            OPENSSL, "pkeyutl", "-decrypt", "-inkey", f"/proc/self/fd/{item.handle}",
            "-pkeyopt", "rsa_padding_mode:oaep", "-pkeyopt", "rsa_oaep_md:sha256",
            "-pkeyopt", "rsa_mgf1_md:sha256", "-pkeyopt", "rsa_oaep_label:" + item.token,
            pass_fds=(item.handle,), cwd="/", env=ENV, stdin=asyncio.subprocess.PIPE,
            stdout=wfd, stderr=NULL)
        os.close(wfd)
        wfd = None
        # One RSA block fits entirely in the pipe. Fail closed on invalid padding.
        await asyncio.wait_for(decrypt.communicate(envelope), 5)
        if decrypt.returncode:
            return 1
        if item.deadline <= time.monotonic():
            return 1
        command = item.program.invocation() if item.program else item.argv
        probe = not item.program and item.argv == ("/usr/bin/id", "-u")
        sudo = await asyncio.create_subprocess_exec(
            SUDO, "-k", "-S", "-p", "", "--", *command, stdin=rfd,
            stdout=asyncio.subprocess.PIPE if probe else NULL, stderr=NULL,
            cwd="/", env=ENV, start_new_session=True)
        if probe:
            uid, _ = await asyncio.wait_for(sudo.communicate(), 30)
            if sudo.returncode != 0 or uid.strip() != b"0":
                return 1
            item.verified_uid = 0
            return 0
        return await asyncio.wait_for(sudo.wait(), 640 if item.program else 600)
    finally:
        os.close(rfd)
        if wfd is not None:
            os.close(wfd)
        await _stop(decrypt)
        await _stop(sudo)


def register(app, session_owner):
    def ticket(request):
        try:
            host = _origin_file.read_text().strip()
        except OSError:
            host = ""
        if (not re.fullmatch(r"[a-z0-9-]+\.trycloudflare\.com", host)
                or request.headers.get("origin") != "https://" + host
                or request.headers.get("x-swarm-admin") != "1"
                or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"):
            raise HTTPException(403, "Usa el enlace remoto vigente.")
        owner = session_owner(request)
        item = _pending
        if not item or not item.valid() or not secrets.compare_digest(item.owner, owner):
            raise HTTPException(409, "Sin solicitud vigente para este navegador.")
        return item

    @app.post("/api/chat/admin/challenge", include_in_schema=False)
    async def challenge(request: Request):
        item = ticket(request)
        extra = None
        if item.program:
            p = item.program
            extra = {"worker": p.worker, "plan": p.plan_id, "revision": p.revision, "network": p.network,
                         "executable": p.identity[0], "digest": p.digest()}
        return JSONResponse({"task": item.task, "argv": item.argv, "key": item.public, "token": item.token, "program": extra,
                                 "seconds": int(item.deadline-time.monotonic())}, headers={"Cache-Control":"no-store"})

    @app.post("/api/chat/admin/decline", include_in_schema=False)
    async def decline(request: Request):
        item = ticket(request)
        if not item.program or not secrets.compare_digest(
                request.headers.get("x-swarm-ticket", "").encode(), item.token.encode()):
            raise HTTPException(409)
        item.claim()
        return Response(status_code=204, headers={"Cache-Control":"no-store"})

    @app.post("/api/chat/admin/confirm", include_in_schema=False)
    async def confirm(request: Request):
        item = ticket(request)
        if (request.headers.get("content-type") != "application/octet-stream"
                or request.headers.get("content-length") != "384"
                or not secrets.compare_digest(request.headers.get("x-swarm-ticket", "").encode(), item.token.encode())):
            raise HTTPException(400, "Solicitud inválida.")
        if item.program and not secrets.compare_digest(
                request.headers.get("x-swarm-program", "").encode(), item.program.digest().encode()):
            raise HTTPException(409, "Vuelve a revisar la orden.")
        data = bytearray()
        async for part in request.stream():
            if len(data) + len(part) > 384:
                raise HTTPException(413)
            data.extend(part)
        if len(data) != 384 or item is not ticket(request):
            raise HTTPException(409)
        now = time.monotonic()
        while _recent and _recent[0] < now - 60:
            _recent.popleft()
        if len(_recent) >= 3:
            raise HTTPException(429, "Espera un minuto.")
        _recent.append(now)
        item.answer.set_result(bytes(data))
        return Response(status_code=202, headers={"Cache-Control": "no-store"})
