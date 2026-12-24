"""Codex CLI runner and JSONL event parser extracted from slot_runners.py."""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any


def parse_codex_jsonl(raw: str) -> tuple[dict[str, Any], dict[str, Any]]:
    now = time.time()
    meta: dict[str, Any] = {}
    try:
        obj = json.loads(raw)
    except ValueError:
        return {"ts": now, "kind": "stdout", "text": raw}, meta

    ev_type = str(obj.get("type", "event"))
    if isinstance(obj.get("model"), str):
        meta["model"] = obj["model"]
    if isinstance(obj.get("thread_id"), str):
        meta["thread_id"] = obj["thread_id"]
    item = obj.get("item") if isinstance(obj.get("item"), dict) else None

    if item:
        itype = item.get("type", "")
        if itype in ("agent_message", "message"):
            text = item.get("text") or ""
            if not text and isinstance(item.get("content"), list):
                text = "\n".join(c.get("text", "") for c in item["content"] if isinstance(c, dict))
            return {"ts": now, "kind": "assistant", "text": text or raw}, meta
        if itype == "reasoning":
            return {"ts": now, "kind": "reasoning", "text": item.get("text", "")}, meta
        if itype in ("command_execution", "tool_call"):
            cmd = item.get("command") or item.get("name") or itype
            status = item.get("status", "")
            return {"ts": now, "kind": "tool", "text": f"{cmd} [{status}]".strip()}, meta
        if itype == "file_change":
            changes = item.get("changes") or []
            paths = ", ".join(c.get("path", "") for c in changes if isinstance(c, dict))
            return {"ts": now, "kind": "file", "text": f"Archivos: {paths or 'actualizados'}"}, meta

    if ev_type == "error":
        return {"ts": now, "kind": "stderr", "text": obj.get("message") or raw}, meta
    if ev_type == "turn.completed":
        usage = obj.get("usage") or {}
        in_tok = int(usage.get("input_tokens", 0))
        out_tok = int(usage.get("output_tokens", 0))
        meta["usage"] = {"input_tokens": in_tok, "output_tokens": out_tok}
        return {"ts": now, "kind": "system", "text": f"Uso acumulado de conversación (in:{in_tok} · out:{out_tok} tokens)"}, meta
    return {"ts": now, "kind": "event", "text": ev_type}, meta


async def run_codex(
    srv: Any,
    hub: Any,
    rt: Any,
    scfg: dict[str, Any],
    prompt: str,
    eff_cwd: Path,
    model: str,
    effort: str,
    sandbox: str,
    images: list[str],
    resume_tid: str | None,
    allow_failover: bool,
    project_id: str,
) -> None:
    last_msg_file = srv.RUNS_DIR / f"slot-{rt.slot_id}-{rt.run_id}-last.md"
    is_ollama = scfg.get("provider") == "ollama"

    cmd = srv.codex_command(
        hub.config, project_id, eff_cwd, sandbox, last_msg_file,
        model, effort, images, resume_tid, is_ollama,
    )

    env = os.environ.copy()
    if not is_ollama:
        env["CODEX_HOME"] = str(srv.profile_dir(rt.slot_id))
    env["NO_COLOR"] = "1"

    quota_error = False
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(eff_cwd),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=16 * 1024 * 1024,
            env=env,
        )
        rt.process = proc
        if proc.stdin:
            proc.stdin.write(prompt.encode("utf-8"))
            await proc.stdin.drain()
            proc.stdin.close()

        async def read_stdout() -> None:
            nonlocal quota_error
            assert proc.stdout is not None
            while True:
                line = await srv._readline_unlimited(proc.stdout)
                if not line:
                    break
                raw = line.decode("utf-8", errors="replace").strip()
                if not raw:
                    continue
                ev, meta = srv.parse_codex_jsonl(raw)
                if ev.get("kind") == "stderr":
                    quota_error = quota_error or srv.is_quota_error(ev.get("text", ""))
                if meta.get("model"):
                    rt.active_model = meta["model"]
                if meta.get("thread_id"):
                    hub.remember_thread(rt, meta["thread_id"])
                if meta.get("usage"):
                    rt.usage = meta["usage"]
                rt.record_event(ev)
                if ev.get("kind") == "assistant" and ev.get("text"):
                    rt.last_message = ev["text"]
                await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

        async def read_stderr() -> None:
            nonlocal quota_error
            assert proc.stderr is not None
            while True:
                line = await srv._readline_unlimited(proc.stderr)
                if not line:
                    break
                raw = line.decode("utf-8", errors="replace").strip()
                if not raw:
                    continue
                quota_error = quota_error or srv.is_quota_error(raw)
                ev = {"ts": time.time(), "kind": "stderr", "text": raw}
                rt.record_event(ev)
                await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

        await asyncio.gather(read_stdout(), read_stderr())
        rc = await proc.wait()
        rt.process = None
        rt.exit_code = rc
        if last_msg_file.exists():
            txt = last_msg_file.read_text(encoding="utf-8", errors="replace").strip()
            if txt:
                rt.last_message = txt
        if rt.status != "stopped":
            rt.status = "done" if rc == 0 else "error"

        if rt.status == "error" and quota_error:
            rt.cooldown_until = time.time() + 900
            if rt.worktree_path:
                rt.last_message = "Cuota agotada. Se conservó el worktree original para continuar la tarea."
            elif allow_failover:
                fb_slot = hub.find_failover_slot(rt.slot_id, sandbox=sandbox)
                if fb_slot:
                    await hub.dispatch_slot(
                        slot_id=fb_slot, prompt=rt.prompt, cwd=rt.cwd, images=images,
                        sandbox=sandbox, allow_failover=False, mission_id=rt.mission_id,
                        kanban_id=rt.kanban_id, project_id=project_id,
                    )
                    rt.failover_to = fb_slot
                    rt.last_message = f"Cuota agotada. Tarea reasignada al slot {fb_slot}."
                    rt.record_event({"ts": time.time(), "kind": "system", "text": rt.last_message})
                    srv.send_desktop_notify(scfg["code"], rt.last_message)
    except Exception as exc:  # noqa: BLE001 - finalize failed runs even for unexpected provider errors
        rt.status = "error"
        rt.record_event({"ts": time.time(), "kind": "stderr", "text": f"Excepción: {exc}"})
