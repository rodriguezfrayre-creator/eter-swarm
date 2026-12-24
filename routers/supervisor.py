"""Supervisor inbox, long-poll wait and Gemini key configuration routes."""

import asyncio
import os
from typing import Any

from fastapi import APIRouter

from models import GeminiKeyReq


def build_router(srv: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/supervisor/inbox")
    async def api_supervisor_inbox(pending: bool = False) -> dict[str, Any]:
        return {"inbox": srv.db.list_supervisor_inbox(30, only_pending=pending)}

    @router.get("/api/supervisor/wait")
    async def api_supervisor_wait(timeout: float = 3600.0) -> dict[str, Any]:
        """Zero-CPU event-driven long-poll for UNIT-00 Antigravity live daemon mode."""
        srv.hub.supervisor_listeners += 1
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        try:
            pending = srv.db.list_supervisor_inbox(10, only_pending=True)
            if not pending:
                srv.hub.supervisor_event.clear()
                try:
                    if timeout > 0:
                        await asyncio.wait_for(srv.hub.supervisor_event.wait(), timeout=timeout)
                    else:
                        await srv.hub.supervisor_event.wait()
                except TimeoutError:
                    return {"ok": True, "timeout": True, "pending": []}
                pending = srv.db.list_supervisor_inbox(10, only_pending=True)

            proj = srv.db.get_project(pending[0]["project_id"]) if pending else srv.hub.active_project()
            proj = proj or srv.hub.active_project()
            recent_chat = srv.db.list_chat_messages(proj["id"], 16)[-12:]
            return {
                "ok": True,
                "timeout": False,
                "project": proj,
                "pending": pending,
                "recent_chat": [
                    {
                        "role": m["role"],
                        "slot_id": m.get("slot_id"),
                        "model": m.get("model"),
                        "content": (m.get("content") or "")[:900],
                    }
                    for m in recent_chat
                ],
            }
        finally:
            srv.hub.supervisor_listeners = max(0, srv.hub.supervisor_listeners - 1)
            await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})

    @router.post("/api/supervisor/gemini-key")
    async def api_supervisor_gemini_key(req: GeminiKeyReq) -> dict[str, Any]:
        srv.hub.config["gemini_api_key"] = req.api_key.strip()
        srv.hub.config["gemini_model"] = req.model.strip() or "gemini-2.5-flash"
        srv.save_config(srv.hub.config)
        try:
            os.chmod(srv.CONFIG_FILE, 0o600)
        except OSError:
            pass
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {
            "ok": True,
            "configured": bool(srv.hub.config["gemini_api_key"]),
            "model": srv.hub.config["gemini_model"],
        }

    return router
