"""OpenCode Go CLI streaming runner extracted from slot_runners.py."""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any


async def run_opencode(
    srv: Any,
    hub: Any,
    rt: Any,
    scfg: dict[str, Any],
    prompt: str,
    eff_cwd: Path,
    model: str,
    images: list[str],
    resume_tid: str | None,
    project_id: str,
    sandbox: str = "workspace-write",
) -> None:
    cmd = srv.opencode_ops.build_opencode_cmd(model=model, prompt=prompt, session_id=resume_tid, images=images)
    env = os.environ.copy()
    if sandbox == "read-only":
        try:
            config = json.loads(env.get("OPENCODE_CONFIG_CONTENT") or "{}")
        except ValueError:
            config = {}
        if not isinstance(config, dict):
            config = {}
        config["permission"] = {
            "*": "deny", "read": "allow", "glob": "allow", "grep": "allow",
            "list": "allow", "webfetch": "allow", "websearch": "allow",
        }
        if (rt.mission_id or "").startswith("fairy-round-"):
            config["permission"].update(webfetch="deny", websearch="deny")
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
        cmd = [part for part in cmd if part != "--auto"]
    opencode_dir = str(Path.home() / ".opencode" / "bin")
    if opencode_dir not in env.get("PATH", ""):
        env["PATH"] = f"{opencode_dir}:{env.get('PATH', '')}"

    err_task = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(eff_cwd),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=16 * 1024 * 1024,
        )
        rt.process = proc

        async def _read_err() -> None:
            assert proc.stderr is not None
            while True:
                raw = await srv._readline_unlimited(proc.stderr)
                if not raw:
                    break
                txt = raw.decode("utf-8", errors="replace").strip()
                if not txt:
                    continue
                ev = {"ts": time.time(), "kind": "stderr", "text": txt[:600]}
                rt.record_event(ev)
                await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

        err_task = asyncio.create_task(_read_err())
        assert proc.stdout is not None
        msg_parts: list[str] = []

        while True:
            raw = await srv._readline_unlimited(proc.stdout)
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                ev_obj = json.loads(line)
            except ValueError:
                ev = {"ts": time.time(), "kind": "event", "text": line[:400]}
                rt.record_event(ev)
                await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})
                continue

            parsed = srv.opencode_ops.parse_opencode_event(ev_obj)
            if parsed["session_id"]:
                hub.remember_thread(rt, parsed["session_id"])
            if parsed["usage"]:
                rt.usage["input_tokens"] = rt.usage.get("input_tokens", 0) + parsed["usage"].get("input_tokens", 0)
                rt.usage["output_tokens"] = rt.usage.get("output_tokens", 0) + parsed["usage"].get("output_tokens", 0)
            if parsed["kind"] and parsed["text"]:
                if parsed["kind"] == "assistant":
                    msg_parts.append(parsed["text"])
                ev = {"ts": time.time(), "kind": parsed["kind"], "text": parsed["text"]}
                rt.record_event(ev)
                await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

        rc = await proc.wait()
        rt.process = None
        await err_task
        rt.exit_code = rc
        rt.last_message = "\n\n".join(p.strip() for p in msg_parts if p.strip()).strip()
        if rt.status != "stopped":
            rt.status = "done" if rc == 0 else "error"

        proj = srv.db.get_project(project_id) or {}
        if rt.status == "done" and sandbox != "read-only" and (proj.get("quality_gates") or []):
            gates = await asyncio.get_running_loop().run_in_executor(
                None, srv.run_quality_gates, eff_cwd, proj["quality_gates"]
            )
            rt.quality_gates = gates
            summary_g = " | ".join(f"{'OK' if g['ok'] else 'FAIL'} {g['command']}" for g in gates)
            ev_g = {"ts": time.time(), "kind": "system", "text": f"Quality Gates: {summary_g}"}
            rt.record_event(ev_g)
            await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev_g})
    except Exception as exc:  # noqa: BLE001 - finalize failed runs even for unexpected provider errors
        rt.status = "error"
        rt.exit_code = 1
        rt.record_event({"ts": time.time(), "kind": "stderr", "text": f"Excepción OpenCode: {exc}"})
    finally:
        if err_task and not err_task.done():
            err_task.cancel()
            await asyncio.gather(err_task, return_exceptions=True)


