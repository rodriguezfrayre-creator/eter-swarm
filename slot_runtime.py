"""SlotRuntime state, process lifecycle helpers, quality gates and auth checks."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import time
from collections import deque
from dataclasses import dataclass, field
from functools import wraps
from inspect import signature
from io import StringIO
from pathlib import Path
from typing import Any

import arch_gate
import db
import ollama_ops
import opencode_ops
import state
import worker_tools
from config import CODEX_BIN, IDLE_TIMEOUT, NOTIFY_BIN, VALID_EFFORTS, profile_dir


def codex_command(
    config: dict[str, Any], project_id: str, cwd: Path, sandbox: str, output: Path,
    model: str, effort: str, images: list[str], resume_tid: str | None, is_ollama: bool,
) -> list[str]:
    # -C and -s belong to exec, including when it has a resume subcommand.
    cmd = [state.resolve("CODEX_BIN", CODEX_BIN), "exec", "-C", str(cwd), "-s", sandbox]
    if resume_tid:
        cmd.append("resume")
    cmd.extend(["--json", "--skip-git-repo-check", "-o", str(output)])
    # Only opt in for the configured project AND its exact canonical workspace.
    # A different dispatch directory must not inherit access from the active project.
    allowed = config.get("codex_network_projects")
    if (sandbox == "workspace-write" and not is_ollama and isinstance(allowed, dict)
            and allowed.get(project_id) == str(cwd.resolve())):
        cmd.extend(["-c", "sandbox_workspace_write.network_access=true"])
    if is_ollama and not resume_tid:
        cmd.extend(["--oss", "--local-provider", "ollama"])
    if model:
        cmd.extend(["-m", model])
    if not is_ollama and effort in VALID_EFFORTS:
        cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
    for img in images:
        cmd.extend(["-i", img])
    if resume_tid:
        cmd.append(resume_tid)
    cmd.append("-")
    return cmd


def send_desktop_notify(title: str, body: str, urgency: str = "normal") -> None:
    if not state.resolve("NOTIFY_BIN", NOTIFY_BIN):
        return
    try:
        subprocess.Popen(
            [state.resolve("NOTIFY_BIN", NOTIFY_BIN), "-a", ".eter Swarm", "-u", urgency, "-t", "4200", title, body[:180]],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


def parse_qa_verdict(text: str) -> str:
    """Parse structured QA verdict: APPROVED, CHANGES_REQUESTED, or UNKNOWN."""
    up = (text or "").upper()
    if re.search(r"\b(CAMBIOS REQUERIDOS|CHANGES REQUESTED|RECHAZADO|NO APROBADO|FAIL)\b", up):
        return "CHANGES_REQUESTED"
    if re.search(r"\b(APROBADO|APPROVED|PASS)\b", up):
        return "APPROVED"
    return "UNKNOWN"


def run_quality_gates(cwd: Path, commands: list[str]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for raw_cmd in commands:
        cmd = (raw_cmd or "").strip()
        if not cmd:
            continue
        t0 = time.time()
        try:
            res = subprocess.run(
                ["bash", "-c", cmd], check=False,
                cwd=str(cwd),
                env=worker_tools.environment(cwd),
                capture_output=True,
                text=True,
                timeout=90,
            )
            results.append(
                {
                    "command": cmd,
                    "ok": res.returncode == 0,
                    "exit_code": res.returncode,
                    "duration_s": round(time.time() - t0, 2),
                    "output": ((res.stdout or "") + "\n" + (res.stderr or "")).strip()[-1500:],
                }
            )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            results.append(
                {
                    "command": cmd,
                    "ok": False,
                    "exit_code": -1,
                    "duration_s": round(time.time() - t0, 2),
                    "output": str(exc),
                }
            )
    results.extend(arch_gate.run_architecture_gates(Path(cwd)))
    return results


def check_slot_auth(slot_cfg: dict[str, Any]) -> dict[str, Any]:
    if slot_cfg.get("provider") == "ollama":
        return ollama_ops.ollama_status()
    if slot_cfg.get("provider") == "opencode":
        return opencode_ops.opencode_status()
    slot_id = int(slot_cfg["id"])
    pdir = state.resolve("profile_dir", profile_dir)(slot_id)
    env = os.environ.copy()
    env["CODEX_HOME"] = str(pdir)
    if not Path(state.resolve("CODEX_BIN", CODEX_BIN)).exists():
        return {"logged_in": False, "detail": "codex CLI no encontrado"}
    try:
        res = subprocess.run([state.resolve("CODEX_BIN", CODEX_BIN), "login", "status"], check=False, env=env, capture_output=True, text=True, timeout=4)
        out = (res.stdout + " " + res.stderr).strip()
        low = out.lower()
        logged_in = res.returncode == 0 and ("logged in" in low or "authenticated" in low)
        return {"logged_in": logged_in, "detail": out or ("Conectada" if logged_in else "Sin sesión")}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"logged_in": False, "detail": str(exc)}


@dataclass
class SlotRuntime:
    slot_id: int
    status: str = "idle"
    run_id: str | None = None
    mission_id: str | None = None
    kanban_id: str | None = None
    thread_id: str | None = None
    project_id: str | None = None
    thread_invalidated: bool = False
    chat_thread_id: str | None = None
    prompt: str = ""
    cwd: str = ""
    active_model: str = ""
    active_effort: str = ""
    routing_reason: str = ""
    usage: dict[str, int] = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0})
    worktree_path: str | None = None
    worktree_branch: str | None = None
    base_sha: str | None = None
    repo_root: str | None = None
    quality_gates: list[dict[str, Any]] = field(default_factory=list)
    cooldown_until: float = 0.0
    failover_to: int | None = None
    started_at: float | None = None
    finished_at: float | None = None
    exit_code: int | None = None
    last_message: str = ""
    web_sources: list[dict[str, str]] = field(default_factory=list)
    learned_entry_id: str = ""
    cognitive_mode: str = ""
    events: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=120))
    _stream_prefix: StringIO = field(default_factory=StringIO, repr=False)
    process: asyncio.subprocess.Process | None = None
    task: asyncio.Task | None = field(default=None, repr=False)
    last_activity: float = field(default_factory=time.monotonic)
    done_event: asyncio.Event | None = None
    auth: dict[str, Any] = field(default_factory=lambda: {"logged_in": False, "detail": "Verificando..."})

    def record_event(self, event: dict[str, Any]) -> None:
        self.last_activity = time.monotonic()
        # Keep the active answer recoverable across snapshots even after log rotation.
        if len(self.events) == self.events.maxlen and self.status == "running":
            oldest = self.events[0]
            if oldest.get("kind") == "assistant":
                self._stream_prefix.write(oldest.get("text") or "")
        text = event.get("text") or ""
        if event.get("kind") != "assistant" and len(text) > 4096:
            event["text"] = text[:3072] + " … " + text[-1021:]
        self.events.append(event)

    def in_cooldown(self) -> bool:
        return self.cooldown_until > time.time()

    def to_public(self) -> dict[str, Any]:
        return {
            "slot_id": self.slot_id,
            "status": self.status,
            "run_id": self.run_id,
            "mission_id": self.mission_id,
            "kanban_id": self.kanban_id,
            "thread_id": self.thread_id,
            "project_id": self.project_id,
            "prompt": self.prompt,
            "cwd": self.cwd,
            "active_model": self.active_model,
            "active_effort": self.active_effort,
            "routing_reason": self.routing_reason,
            "usage": self.usage,
            "worktree_path": self.worktree_path,
            "worktree_branch": self.worktree_branch,
            "base_sha": self.base_sha,
            "repo_root": self.repo_root,
            "quality_gates": self.quality_gates,
            "cooldown_remaining_s": max(0, int(self.cooldown_until - time.time())),
            "failover_to": self.failover_to,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "exit_code": self.exit_code,
            "last_message": self.last_message,
            "web_sources": self.web_sources,
            "learned_entry_id": self.learned_entry_id,
            "cognitive_mode": self.cognitive_mode,
            "events": list(self.events) if self.status == "running" else [
                {**event, "text": event["text"][:4095] + "…"}
                if len(event.get("text") or "") > 4096 else event for event in self.events
            ],
            "stream_prefix": self._stream_prefix.getvalue() if self.status == "running" else "",
            "auth": self.auth,
        }


# Silence, not elapsed run time, determines when the watchdog fires.


async def _terminate_process(proc) -> None:
    if proc is None or getattr(proc, "returncode", None) is not None:
        return
    try:
        proc.terminate()
        await asyncio.wait_for(proc.wait(), timeout=3)
    except TimeoutError:
        proc.kill()
        await asyncio.wait_for(proc.wait(), timeout=3)
    except ProcessLookupError:
        pass


def _managed_run(fn):
    parameters = signature(fn)

    @wraps(fn)
    async def run(self, rt, scfg, *args, **kwargs):
        bound = parameters.bind(self, rt, scfg, *args, **kwargs)
        project_id = bound.arguments.get("project_id") or rt.project_id or db.DEFAULT_PROJECT_ID
        task = asyncio.current_task()
        loop = asyncio.get_running_loop()
        rt.last_activity = time.monotonic()

        def watch():
            nonlocal timer
            left = state.resolve("IDLE_TIMEOUT", IDLE_TIMEOUT) - (time.monotonic() - rt.last_activity)
            if left > 0:
                timer = loop.call_later(left, watch)
            elif not task.done():
                rt.record_event({"ts": time.time(), "kind": "stderr",
                                 "text": "Unidad sin actividad. Revisa el resultado parcial antes de reintentar."})
                task.cancel()

        timer = loop.call_later(state.resolve("IDLE_TIMEOUT", IDLE_TIMEOUT), watch)
        try:
            await fn(self, rt, scfg, *args, **kwargs)
        except asyncio.CancelledError:
            rt.status = "stopped"
            rt.exit_code = -1
            raise
        except Exception as exc:  # noqa: BLE001 - finalize failed runs even for unexpected provider errors
            rt.status, rt.exit_code = "error", 1
            rt.record_event({"ts": time.time(), "kind": "stderr", "text": f"Error de preparación: {exc}"})
        finally:
            timer.cancel()
            try:
                await _terminate_process(rt.process)
            except (OSError, TimeoutError):
                rt.status, rt.exit_code = "error", 1
                rt.record_event({"ts": time.time(), "kind": "stderr", "text": "No se pudo confirmar la parada del proceso."})
            await _finish_run(self, rt, scfg, project_id)

    return run


async def _finish_run(hub, rt, scfg, project_id):
    # Retain a process that did not acknowledge termination. Dispatch must stay blocked.
    if rt.process is not None and rt.process.returncode is not None:
        rt.process = None
    rt.finished_at = time.time()
    rt.task = None
    if rt.status == "error" and rt.exit_code is None:
        rt.exit_code = 1
    if not rt.last_message and rt.status != "done":
        rt.last_message = rt._stream_prefix.getvalue() + "".join(
            e.get("text") or "" for e in rt.events if e.get("kind") == "assistant")
    rt._stream_prefix = StringIO()
    try:
        try:
            db.save_run(
                {
                    "run_id": rt.run_id,
                    "project_id": project_id,
                    "mission_id": rt.mission_id,
                    "slot_id": rt.slot_id,
                    "thread_id": rt.thread_id,
                    "model": rt.active_model,
                    "effort": rt.active_effort,
                    "routing_reason": rt.routing_reason,
                    "status": rt.status,
                    "exit_code": rt.exit_code,
                    "input_tokens": rt.usage.get("input_tokens", 0),
                    "output_tokens": rt.usage.get("output_tokens", 0),
                    "cwd": rt.cwd,
                    "worktree_path": rt.worktree_path,
                    "worktree_branch": rt.worktree_branch,
                    "base_sha": rt.base_sha,
                    "quality_gates_json": json.dumps(rt.quality_gates, ensure_ascii=False),
                    "prompt": rt.prompt[:2000],
                    "last_message": rt.last_message,
                    "started_at": rt.started_at,
                    "finished_at": rt.finished_at,
                }
            )
        except Exception:  # noqa: BLE001 - always signal completion after persistence failure
            rt.status, rt.exit_code = "error", 1
            rt.record_event({"ts": time.time(), "kind": "stderr",
                             "text": "No se pudo guardar la ejecución. El resultado sigue en memoria."})
        if rt.kanban_id and not rt.failover_to:
            db.finish_kanban_run(rt.kanban_id, rt.run_id, rt.status)
    except Exception:  # noqa: BLE001 - always signal completion after persistence failure
        rt.status, rt.exit_code = "error", 1
        rt.record_event({"ts": time.time(), "kind": "stderr", "text": "Error al actualizar la tarjeta Kanban."})
    finally:
        if rt.done_event:
            rt.done_event.set()
    if rt.status == "done":
        state.resolve("send_desktop_notify", send_desktop_notify)(f"{scfg['code']} · {scfg.get('name', 'Fairy Local')} terminó", (rt.last_message or "Listo")[:120])
    elif rt.status == "error":
        state.resolve("send_desktop_notify", send_desktop_notify)(f"{scfg['code']} falló", f"Exit {rt.exit_code}", "critical")
    await hub.broadcast({"type": "state", "state": hub.snapshot()})


async def _readline_unlimited(stream: asyncio.StreamReader) -> bytes:
    buf = bytearray()
    while True:
        try:
            chunk = await stream.readuntil(b"\n")
            buf.extend(chunk)
            return bytes(buf)
        except asyncio.IncompleteReadError as exc:
            buf.extend(exc.partial)
            return bytes(buf)
        except asyncio.LimitOverrunError as exc:
            chunk = await stream.readexactly(exc.consumed)
            buf.extend(chunk)


