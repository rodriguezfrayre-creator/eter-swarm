"""Local mission telemetry. No chat, command, provider output or exception text crosses this boundary."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import time
from contextlib import contextmanager

import db

log = logging.getLogger(__name__)
DIAGNOSTICS = frozenset(
    {
        "timeout",
        "binario no encontrado",
        "permiso denegado",
        "error de modelo",
        "cancelado",
        "salida distinta de cero",
    }
)
ORIGINS = frozenset({"user", "stop_all", "shutdown", "internal"})
# Reject the whole field, never a truncated prefix. Only identifiers are eligible.
_PRIVATE = re.compile(
    r"authorization|bearer|api[-_ ]?key|token|secret|password|(?:^|[^a-z0-9])"
    r"(?:sk[-_]|gh[pousr]_|github_pat_|xox[baprs]-|AIza|AKIA|eyJ)|[a-z0-9]{32,}",
    re.IGNORECASE,
)


def _identifier(value, pattern):
    if (
        isinstance(value, str)
        and re.fullmatch(pattern, value)
        and not _PRIVATE.search(value)
    ):
        return value
    return "[redacted]"


def _append(flow, event, task_id=None, details=None):
    try:
        mission = flow.get("mission_id") or (flow.get("plan") or {}).get("plan_id")
        if (
            mission
            and not flow.get("chatting")
            and _identifier(mission, r"[a-zA-Z0-9_-]{1,64}") == mission
        ):
            db.append_mission_event(
                mission, flow["revision"], event, task_id, details or {}
            )
    except Exception:  # noqa: BLE001 - optional audit storage must never affect control flow
        log.warning("No se pudo guardar un evento de misión")


def record(flow, event):
    if event in {
        "plan_created",
        "approved",
        "dispatched",
        "copy_applied",
        "copy_discarded",
        "copy_rolled_back",
    }:
        _append(flow, event)


def cancelled(flow, origin):
    _append(
        flow,
        "cancelled",
        details={"origin": origin if origin in ORIGINS else "internal"},
    )


def _failure(exc, code):
    if isinstance(exc, asyncio.CancelledError):
        return "cancelado"
    if isinstance(exc, FileNotFoundError):
        return "binario no encontrado"
    text = str(exc).lower() if isinstance(exc, RuntimeError) else ""
    if (
        isinstance(exc, TimeoutError)
        or "tiempo de respuesta" in text
        or "sin respuesta inicial" in text
    ):
        return "timeout"
    if (
        isinstance(exc, PermissionError)
        or "denegó el acceso" in text
        or "escritura bloqueada" in text
    ):
        return "permiso denegado"
    if "falta una herramienta" in text:
        return "binario no encontrado"
    if code and not any(
        word in text for word in ("modelo incompatible", "saturad", "cuota", "caducada")
    ):
        return "salida distinta de cero"
    return "error de modelo"


class Worker:
    """One task, possibly multiple sequential CLI attempts (capacity fallback)."""

    def __init__(self, flow, task_id, role):
        # Pass no reference to the plan, history or dependency results to the adapter.
        self.flow = {
            "mission_id": flow.get("mission_id")
            or (flow.get("plan") or {}).get("plan_id"),
            "revision": flow.get("revision", 0),
        }
        self.task_id = _identifier(task_id, r"[a-zA-Z0-9_-]{1,48}")
        # A roster label may include a customized display name. Keep its stable role ID.
        self.role = _identifier(role.split(" · ")[0], r"[\w -]{1,48}")
        self.started = None
        self.code = None
        self.stdout = self.stderr = 0
        self.diagnostic = None

    def start(self, prompt, model, write, network, execute, mcp):
        if self.started is not None:
            self.finish("error de modelo")
        self.started = time.monotonic()
        self.code = self.diagnostic = None
        self.stdout = self.stderr = 0
        data = prompt.encode("utf-8", errors="replace")
        _append(
            self.flow,
            "worker_started",
            self.task_id,
            {
                "role": self.role,
                "model": _identifier(
                    model, r"[\w.-]{1,96}(?:/[\w.-]{1,96})?(?:#[\w.-]{1,32})?"
                ),
                "write": bool(write),
                "network": bool(network),
                "execute": bool(execute),
                "mcp": bool(mcp),
                "prompt_bytes": len(data),
                "prompt_sha256": hashlib.sha256(data).hexdigest(),
            },
        )

    @contextmanager
    def streams(self, stdout, stderr):
        try:
            yield
        except (FileNotFoundError, PermissionError, TimeoutError) as exc:
            self.diagnostic = _failure(exc, self.code)
            raise
        finally:
            # File offsets may have changed while parsing a bounded tail.
            try:
                self.stdout = os.fstat(stdout.fileno()).st_size
                self.stderr = os.fstat(stderr.fileno()).st_size
            except (OSError, ValueError):
                pass

    def finish(self, diagnostic=None):
        if self.started is None:
            return
        details = {
            "duration_ms": round((time.monotonic() - self.started) * 1000),
            "exit_code": self.code,
            "stdout_bytes": self.stdout,
            "stderr_bytes": self.stderr,
        }
        if diagnostic in DIAGNOSTICS:
            details["diagnostic"] = diagnostic
        _append(self.flow, "worker_finished", self.task_id, details)
        self.started = None

    @contextmanager
    def attempt(self):
        try:
            yield
        except BaseException as exc:
            self.finish(self.diagnostic or _failure(exc, self.code))
            raise
        else:
            self.finish(self.diagnostic)
