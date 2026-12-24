"""System state, usage, settings, branding, uploads and legacy 409 routes."""

import asyncio
import re
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

import agent_registry
import chat_access
import opencode_ops
from config import DEFAULT_BRANDING
from models import BrandingReq, ClaudeIdentityReq, SettingsReq


def build_router(srv: Any) -> APIRouter:
    router = APIRouter()

    # Keep a clear failure for outdated clients rather than running unreviewed actions.
    @router.post("/api/dispatch", include_in_schema=False)
    @router.post("/api/slots/{slot_id}/dispatch", include_in_schema=False)
    @router.post("/api/slots/{slot_id}/diff-feedback", include_in_schema=False)
    @router.post("/api/missions", include_in_schema=False)
    @router.post("/api/pipeline", include_in_schema=False)
    @router.post("/api/kanban/run-ready", include_in_schema=False)
    @router.post("/api/kanban/{task_id}/launch", include_in_schema=False)
    @router.post("/api/supervisor/reply", include_in_schema=False)
    async def legacy_dispatch_disabled():
        raise HTTPException(409, "Solicita el plan al IA Leader en el chat y aprueba su versión vigente.")

    @router.get("/api/state")
    async def api_state() -> dict[str, Any]:
        return srv.hub.snapshot()

    @router.get("/api/usage/phases")
    async def api_usage_phases(project_id: str | None = None, mission_id: str | None = None):
        import mission_insights
        import usage_meter

        data = await asyncio.to_thread(usage_meter.summary, project_id, mission_id)
        if project_id and not mission_id:
            data["performance"] = await asyncio.to_thread(mission_insights.stats, project_id)
        return data

    @router.post("/api/auth/refresh")
    async def api_refresh_auth(slot_id: int | None = None) -> dict[str, Any]:
        await srv.hub.refresh_auth(slot_id)
        return {"ok": True, "slots": {k: v.auth for k, v in srv.hub.runtimes.items()}}

    @router.post("/api/settings")
    async def api_settings(req: SettingsReq) -> dict[str, Any]:
        if req.theme is not None:
            srv.hub.config["theme"] = req.theme
        if req.default_cwd is not None:
            srv.hub.config["default_cwd"] = req.default_cwd
        if req.quality_gates is not None:
            srv.hub.config["quality_gates"] = [g.strip() for g in req.quality_gates if g.strip()]
        if req.opencode_go_monthly_usd is not None:
            srv.hub.config["opencode_go_monthly_usd"] = max(5.0, min(1000.0, float(req.opencode_go_monthly_usd)))
        srv.save_config(srv.hub.config)
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True, "config": srv.hub.config}

    @router.get("/api/opencode/usage")
    async def api_opencode_usage() -> dict[str, Any]:
        budget = float(srv.hub.config.get("opencode_go_monthly_usd") or 60.0)
        return await asyncio.to_thread(opencode_ops.read_opencode_go_usage, monthly_budget_usd=budget)

    @router.post("/api/branding")
    async def api_branding(req: BrandingReq) -> dict[str, Any]:
        branding = dict(srv.hub.config.get("branding") or DEFAULT_BRANDING)
        for key in ("app_name", "app_subtitle", "user_name", "supervisor_name", "supervisor_handle"):
            val = getattr(req, key)
            if val is not None and val.strip():
                cleaned = val.strip()[:60]
                if key == "supervisor_handle":
                    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "", cleaned.lstrip("@")).lower() or "antigravity"
                branding[key] = cleaned
        srv.hub.config["branding"] = branding
        srv.save_config(srv.hub.config)
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True, "branding": branding}

    @router.get("/api/uploads/{fname}")
    async def api_get_upload(fname: str) -> FileResponse:
        target = (srv.UPLOADS_DIR / fname).resolve()
        if (
            not re.fullmatch(r"img-[0-9]+-[a-f0-9]{6}\.(jpg|png|webp)", fname)
            or target.parent != srv.UPLOADS_DIR.resolve()
            or not target.is_file()
        ):
            raise HTTPException(status_code=404, detail="Imagen no encontrada")
        return FileResponse(target)

    @router.patch("/api/branding/claude")
    async def update_claude_identity(req: ClaudeIdentityReq) -> dict[str, Any]:
        handle = req.handle.removeprefix("@").lower()
        if not re.fullmatch(r"[a-z0-9_-]{1,64}", handle):
            raise HTTPException(422, "Usa letras sin acentos, números, guion o guion bajo para el alias.")
        if any(handle == slot.get("handle") for slot in srv.hub.config["slots"]) or handle == srv.hub.config.get(
            "branding", {}
        ).get("supervisor_handle"):
            raise HTTPException(409, "Este alias ya está en uso.")
        agent_registry.check_handle(srv.hub, handle, chat_access.CLAUDE)
        identity = {"name": req.name, "handle": handle, "role": req.role}
        srv.save_config({**srv.hub.config, "claude_identity": identity})
        srv.hub.config["claude_identity"] = identity
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True, "slot": chat_access.claude_identity(srv.hub)}

    return router
