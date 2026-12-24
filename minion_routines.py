"""Personal schedules. One serialized, read-only turn per occurrence, no fallback."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

import agent_registry
import chat_access
import db
import odyssey_store as store

log = logging.getLogger(__name__)
AgentId = agent_registry.AgentId
GENERAL = chat_access.GENERAL


def identity(hub, sid):
    if sid >= 9:
        agent = agent_registry.find(hub, sid)
        return {k: agent[k] for k in ("id", "name", "role")}
    agent = (
        chat_access.claude_identity(hub) if sid == chat_access.CLAUDE else hub.get_slot_cfg(sid)
    )
    if agent.get("provider") not in ("codex", "opencode", "claude"):
        raise HTTPException(404, "Este minion no está disponible.")
    return {"id": sid, "name": agent["name"], "role": agent.get("role", "")}


class Request(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, str_strip_whitespace=True
    )
    agent_id: AgentId


class Schedule(Request):
    title: str = Field(min_length=1, max_length=100)
    kind: Literal["reminder", "prompt"]
    prompt: str = Field(default="", max_length=4000)
    repeat: Literal["once", "daily", "weekly"]
    at: float
    zone: str = Field(max_length=100)


class Change(Request):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    action: Literal["pause", "resume", "delete"]


def next_time(at, repeat, zone, now):
    """Preserve local clock time through DST. Don't replay a backlog after downtime."""
    if repeat == "once":
        return at
    tz = ZoneInfo(zone)
    start = datetime.fromtimestamp(at, tz)
    days = 1 if repeat == "daily" else 7
    elapsed = (datetime.fromtimestamp(now, tz).date() - start.date()).days
    candidate = start + timedelta(days=max(0, elapsed // days) * days)
    if candidate.timestamp() <= now:
        candidate += timedelta(days=days)
    return candidate.timestamp()


def schedule(req):
    now = time.time()
    if not now < req.at < now + 10 * 366 * 86400:
        raise HTTPException(
            422, "Elige una fecha futura dentro de los próximos diez años."
        )
    if req.kind == "prompt" and not req.prompt:
        raise HTTPException(422, "Escribe una instrucción para el minion.")
    try:
        ZoneInfo(req.zone)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise HTTPException(422, "Zona horaria no válida.") from exc
    key, thread = uuid.uuid4().hex, uuid.uuid4().hex
    with store._write_transaction() as con:
        con.execute(
            """INSERT INTO odyssey_threads(project_id,id,title,created_at,agent_id)
                       VALUES(?,?,?,?,?)""",
            (GENERAL, thread, "Rutina · " + req.title, now, req.agent_id),
        )
        con.execute(
            """INSERT INTO minion_routines
            (id,agent_id,title,kind,prompt,repeat,at,zone,thread_id) VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                key,
                req.agent_id,
                req.title,
                req.kind,
                req.prompt,
                req.repeat,
                req.at,
                req.zone,
                thread,
            ),
        )
    return {"id": key, "thread_id": thread}


def change(req):
    with store._write_transaction() as con:
        args = (req.id, req.agent_id)
        row = con.execute(
            "SELECT * FROM minion_routines WHERE id=? AND agent_id=?", args
        ).fetchone()
        if not row:
            raise HTTPException(404, "No se encontró la rutina de este minion.")
        if row["status"] == "running":
            raise HTTPException(409, "La rutina está en curso.")
        if req.action == "delete":
            con.execute("DELETE FROM minion_routines WHERE id=? AND agent_id=?", args)
        elif req.action == "pause":
            con.execute(
                "UPDATE minion_routines SET enabled=0 WHERE id=? AND agent_id=?", args
            )
        else:
            at = row["at"]
            if at <= time.time():
                if row["repeat"] == "once":
                    raise HTTPException(
                        409, "Esta fecha ya pasó. Crea una nueva rutina."
                    )
                at = next_time(at, row["repeat"], row["zone"], time.time())
            con.execute(
                "UPDATE minion_routines SET enabled=1, at=? WHERE id=? AND agent_id=?",
                (at, *args),
            )
    return {"ok": True}


def register(app, hub):
    @app.get("/api/minions/{sid}")
    async def profile(sid: int):
        if sid < 9 and sid not in (1, 2, 3, 4, 5, 7, 8):
            raise HTTPException(404, "Minion desconocido.")
        agent = identity(hub, sid)
        with db.connection_scope(), db._conn() as con:
            routines = [
                dict(r)
                for r in con.execute(
                    "SELECT * FROM minion_routines WHERE agent_id=? ORDER BY enabled DESC, at",
                    (sid,),
                )
            ]
            threads = store.threads(GENERAL, agent_id=sid)
        return {**agent, **threads, "routines": routines}

    @app.post("/api/minions/routines")
    async def create_routine(req: Schedule):
        identity(hub, req.agent_id)
        return schedule(req)

    @app.post("/api/minions/routines/change")
    async def modify_routine(req: Change):
        identity(hub, req.agent_id)
        return change(req)


def claim(now):
    with store._write_transaction() as con:
        row = con.execute(
            """SELECT * FROM minion_routines WHERE enabled=1 AND at<=?
            AND status!='running' ORDER BY at, rowid LIMIT 1""",
            (now,),
        ).fetchone()
        if not row:
            return None
        at = next_time(row["at"], row["repeat"], row["zone"], now)
        con.execute(
            """UPDATE minion_routines SET status='running',last_at=?,at=?,enabled=?
                       WHERE id=?""",
            (now, at, row["repeat"] != "once", row["id"]),
        )
        return dict(row)


async def execute(hub, job):
    sid = job["agent_id"]
    status = "done"
    try:
        agent = identity(hub, sid)
        answer = "Recordatorio · " + job["title"]
        if job["kind"] == "prompt":
            await chat_access.select(hub.coordinator, sid)
            flow = {
                "project_id": GENERAL,
                "chat_turn": "routine-" + uuid.uuid4().hex,
                "chatting": True,
                "cwd": "",
                "allow_write": False,
            }
            answer = await hub.coordinator.turn(
                flow,
                sid,
                "Eres el minion identificado en agent. Responde a la tarea programada en el idioma del usuario. "
                "Solo lectura, sin acciones externas. No dispones de archivos privados ni de otros chats. "
                "Puedes consultar información pública y citar sus enlaces. Indica cualquier limitación.",
                {
                    "agent": agent,
                    "question": job["prompt"],
                    "date": datetime.now(ZoneInfo(job["zone"])).isoformat(),
                },
                web_chat=True,
            )
            if not answer.strip():
                raise ValueError("empty response")
    except asyncio.CancelledError:
        status = "interrupted"
        raise
    except Exception as exc:  # noqa: BLE001 - isolate provider failures without recording private output
        log.warning("Rutina %s: %s", job["id"], type(exc).__name__)
        status = "error"
        answer = "No pude completar la rutina. Revisa la conexión, la sesión y la cuota de este minion."
    finally:
        # Commit the delivered message and its status together.
        with db.connection_scope(), db._conn() as con:
            con.execute(
                "UPDATE minion_routines SET status=? WHERE id=?", (status, job["id"])
            )
            if status != "interrupted":
                db.add_chat_message(
                    {
                        "id": uuid.uuid4().hex,
                        "project_id": GENERAL,
                        "thread_id": job["thread_id"],
                        "role": "leader",
                        "slot_id": sid,
                        "content": answer,
                        "cognitive_mode": "ROUTINE",
                        "model": "Rutina",
                    }
                )
    await hub.coordinator.publish(GENERAL)


async def stop_current(hub):
    task = getattr(hub, "routine_task", None)
    if task and not task.done():
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def tick(hub):
    if getattr(hub, "routine_task", None) or hub.coordinator.jobs:
        return
    job = claim(time.time())
    if not job:
        return
    hub.routine_task = asyncio.create_task(execute(hub, job))
    try:
        await asyncio.gather(hub.routine_task, return_exceptions=False)
    except asyncio.CancelledError:
        if asyncio.current_task().cancelling():
            raise
    finally:
        hub.routine_task = None


async def clock(hub):
    with db._conn() as con:
        con.execute(
            "UPDATE minion_routines SET status='interrupted' WHERE status='running'"
        )
    while True:
        try:
            await tick(hub)
        except Exception:
            log.exception("No se pudo procesar la rutina")
        await asyncio.sleep(15)
