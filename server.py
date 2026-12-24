#!/usr/bin/env python3
""".eter Swarm — Studio, hierarchical approval controller and local project services."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import shutil  # noqa: F401
import subprocess  # noqa: F401
import sys
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

import agent_registry
import attachments
import chat_access
import chat_media
import cognitive_ops  # noqa: F401
import db
import docs_ops
import fairy_control
import fairy_expression  # noqa: F401
import fairy_rounds
import git_ops  # noqa: F401
import minion_routines  # noqa: F401
import mobile_approval
import odyssey_api
import odyssey_store
import ollama_ops  # noqa: F401
import opencode_ops
import pdf_ops  # noqa: F401
import remote_service
import slot_runners
import state
import studio_references
import studio_skills
import web_ops  # noqa: F401
from config import (  # noqa: F401
    ANTIGRAVITY_MCP_CONFIG,
    APP_DIR,
    ATTACHMENT_COOKIE,
    CODEX_BIN,
    CONFIG_FILE,
    CONFIG_ROOT,
    DEFAULT_BRANDING,
    DEFAULT_SLOTS,
    ETER_THEME_FILE,
    GLOBAL_CODEX_MODELS,
    HANDLE_DEFAULTS,
    IDLE_TIMEOUT,
    LIBRARY_DIR,
    MENTION_RE,
    NOTIFY_BIN,
    PROFILES_DIR,
    RECIPE_WORKER_LOCK,
    RUNS_DIR,
    SPECIALTY_DEFAULTS,
    STATIC_DIR,
    UPLOADS_DIR,
    VALID_EFFORTS,
    ensure_dirs,
    is_recipe_worker_busy,
    load_config,
    profile_dir,
    read_eter_theme,
    save_config,
)
from models import (  # noqa: F401
    ApplyPatchReq,
    AttachmentKey,
    BrandingReq,
    CancelReq,
    ChatReq,
    ClaudeIdentityReq,
    CustomThemeReq,
    DocWriteReq,
    GeminiKeyReq,
    KanbanCreateReq,
    KanbanPatchReq,
    KnowledgeCreateReq,
    KnowledgeLearnReq,
    MissionActionReq,
    PinDecisionReq,
    PreviewStartReq,
    ProjectCreateReq,
    ProjectPatchReq,
    SettingsReq,
    SlotUpdateReq,
)

_QUOTA_CACHE = state.QUOTA_CACHE
_QUOTA_SCANS = state.QUOTA_SCANS


from hub import SwarmHub
from lifecycle import (  # noqa: F401
    clean_temporary_attachments,
    lifespan,
    refresh_dashboard_quotas,
)
from slot_catalog import (  # noqa: F401
    _apply_quota_resets,
    _codex_model_entries,
    _recent_quota_lines,
    is_quota_error,
    read_slot_models,
    read_slot_quota,
    supervisor_recommend,
    unit_access,
)
from slot_runtime import (  # noqa: F401
    SlotRuntime,
    _finish_run,
    _managed_run,
    _readline_unlimited,
    _terminate_process,
    check_slot_auth,
    codex_command,
    parse_qa_verdict,
    run_quality_gates,
    send_desktop_notify,
)

parse_codex_jsonl = slot_runners.parse_codex_jsonl


hub = SwarmHub()
fairy_ops = fairy_control.Control(hub,CONFIG_ROOT,CODEX_BIN,profile_dir,read_slot_quota,is_recipe_worker_busy)
rounds = fairy_rounds.Rounds(fairy_ops, Path.home() / "proyectos/fairy-mando")
state.register_singletons(hub, fairy_ops, rounds)


app = FastAPI(title=".eter Swarm · IA Leader", lifespan=lifespan)



agent_registry.register(app, hub, save_config, CONFIG_ROOT, profile_dir, CODEX_BIN, check_slot_auth, is_recipe_worker_busy)
odyssey_api.register(app, hub)


# Keep a clear failure for outdated clients rather than running unreviewed actions.
@app.post("/api/dispatch", include_in_schema=False)
@app.post("/api/slots/{slot_id}/dispatch", include_in_schema=False)
@app.post("/api/slots/{slot_id}/diff-feedback", include_in_schema=False)
@app.post("/api/missions", include_in_schema=False)
@app.post("/api/pipeline", include_in_schema=False)
@app.post("/api/kanban/run-ready", include_in_schema=False)
@app.post("/api/kanban/{task_id}/launch", include_in_schema=False)
@app.post("/api/supervisor/reply", include_in_schema=False)
async def legacy_dispatch_disabled():
    raise HTTPException(409, "Solicita el plan al IA Leader en el chat y aprueba su versión vigente.")


@app.middleware("http")
async def _no_stale_static_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/assets/"):
        # Large local fonts and backgrounds have Starlette ETags for revalidation.
        response.headers["Cache-Control"] = "private, max-age=3600"
    elif request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


def parse_chat_mentions(
    message: str,
    slots_cfg: list[dict[str, Any]],
    branding: dict[str, Any] | None = None,
) -> list[int]:
    """Parse @mentions in a Chat Estudio message into ordered unique slot IDs (0=Supervisor, 1..7=Units)."""
    aliases: dict[str, list[int]] = {
        "antigravity": [0],
        "supervisor": [0],
        "agy": [0],
        "unit0": [0],
        "unit00": [0],
        "unit-00": [0],
        "astra": [1],
        "arquitecto": [1],
        "unit1": [1],
        "unit01": [1],
        "unit-01": [1],
        "hoshimi": [2],
        "ui": [2],
        "unit2": [2],
        "unit02": [2],
        "unit-02": [2],
        "silver": [3],
        "sol": [3],
        "backend": [3],
        "unit3": [3],
        "unit03": [3],
        "unit-03": [3],
        "stelle": [4],
        "qa": [4],
        "unit4": [4],
        "unit04": [4],
        "unit-04": [4],
        "blade": [5],
        "batch": [5],
        "unit5": [5],
        "unit05": [5],
        "unit-05": [5],
        "fairy": [6],
        "local": [6],
        "ollama": [6],
        "unit6": [6],
        "unit06": [6],
        "unit-06": [6],
        "opencode": [7],
        "go": [7],
        "unit7": [7],
        "unit07": [7],
        "unit-07": [7],
    }
    if branding:
        sup_h = re.sub(r"[^a-z0-9_-]+", "", (branding.get("supervisor_handle") or "").lower().lstrip("@"))
        if sup_h:
            aliases[sup_h] = [0]
        sup_first = re.sub(r"[^a-z0-9_-]+", "", (branding.get("supervisor_name") or "").split()[0].lower()) if branding.get("supervisor_name") else ""
        if sup_first:
            aliases[sup_first] = [0]

    # Dynamic aliases from custom handles & slot names in config
    active_council = [0]
    for s in slots_cfg:
        sid = int(s["id"])
        custom_h = re.sub(r"[^a-z0-9_-]+", "", (s.get("handle") or "").lower().lstrip("@"))
        if custom_h:
            aliases[custom_h] = [sid]
        first = re.sub(r"[^a-z0-9_-]+", "", (s.get("name") or "").split()[0].lower()) if s.get("name") else ""
        if first and first not in aliases:
            aliases[first] = [sid]
        if not s.get("reserved") and sid in (1, 3, 4, 6, 7):
            active_council.append(sid)
    aliases["todos"] = active_council
    aliases["all"] = active_council
    aliases["consejo"] = active_council
    aliases["debate"] = active_council

    found: list[int] = []
    for raw_tag in MENTION_RE.findall(message or ""):
        key = raw_tag.lower()
        for sid in aliases.get(key, []):
            if sid not in found:
                found.append(sid)
    return found


@app.get("/api/chat/{message_id}/content")
async def api_chat_content(message_id: str, project_id: str) -> dict[str, str]:
    if project_id not in (chat_access.GENERAL,hub.active_project()["id"]):
        raise HTTPException(409, "El proyecto activo cambió")
    content = db.chat_content(project_id, message_id)
    if content is None:
        raise HTTPException(404, "Mensaje no disponible")
    return {"content": content}




def attachment_owner(request: Request | None):
    token = request.cookies.get(ATTACHMENT_COOKIE, "") if request else ""
    if re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        owner = hashlib.sha256(token.encode()).hexdigest()
        if db.has_attachment_session(owner):
            return owner
    raise HTTPException(401, "Abre una sesión del compositor para usar adjuntos.")


remote_service.register(app, hub, save_config, attachment_owner)
mobile_approval.register(app, attachment_owner)
chat_access.register(app, attachment_owner)


@app.get("/api/chat/models/{sid}")
async def chat_models(sid: int):
    return {"models": await chat_access.model_options(hub, sid)}
studio_skills.register(app, hub, attachment_owner)


@app.get("/api/chat/studio/references/{code}")
async def reference_sample(code: str, small: bool = False):
    image = await studio_references.sample(code, small)
    if not image:
        raise HTTPException(404, "No se pudo cargar esta referencia.")
    return Response(image, media_type="image/jpeg", headers={
        "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'inline; filename="Referencia-{code}.jpg"',
    })


@app.post("/api/chat/attachment-session")
async def api_attachment_session(request: Request, response: Response):
    origin = request.headers.get("origin")
    if (request.headers.get("x-swarm-session") != "studio"
            or (origin and origin != f"{request.url.scheme}://{request.url.netloc}")):
        raise HTTPException(403, "Origen de sesión inválido.")
    try:
        attachment_owner(request)
    except HTTPException:
        token = secrets.token_urlsafe(32)
        db.add_attachment_session(hashlib.sha256(token.encode()).hexdigest())
        response.set_cookie(ATTACHMENT_COOKIE, token, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", max_age=30 * attachments.TTL)
    response.headers["Cache-Control"] = "no-store"
    return attachments.policy()


@app.put("/api/chat/attachments/{upload_key}")
async def api_put_attachment(upload_key: AttachmentKey, project_id: str, request: Request):
    owner = attachment_owner(request)
    if project_id not in (chat_access.GENERAL,hub.active_project()["id"]):
        raise HTTPException(409, "El proyecto activo cambió.")
    name = attachments.filename(unquote(request.headers.get("x-file-name", "")))
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > attachments.MAX_BYTES:
            raise HTTPException(413, "El archivo supera los 12 MB.")
        body.extend(chunk)
    data = bytes(body)
    mime = await asyncio.to_thread(attachments.media_type, name, data)
    try:
        return db.store_attachment(file_id=uuid.uuid4().hex, project_id=project_id, owner=owner,
                                   upload_key=upload_key, name=name, media_type=mime, content=data,
                                   ttl=attachments.TTL, quota=3 * attachments.MAX_FILES)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(409, str(exc)) from exc


@app.delete("/api/chat/attachments/{upload_key}")
async def api_discard_attachment(upload_key: AttachmentKey, project_id: str, request: Request):
    db.discard_attachment(project_id, attachment_owner(request), upload_key)
    return {"ok": True}


def attachment_response(file):
    return Response(file["content"], media_type=file["media_type"], headers={
        "Content-Security-Policy": "sandbox; default-src 'none'",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(file["name"], safe=""),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })


async def chat_preview(file_id, owner, small, general=False):
    try:
        image = await chat_media.preview(chat_access.GENERAL if general else hub.active_project()["id"], file_id, owner, small)
    except ValueError as exc:
        raise HTTPException(415, "No se puede mostrar esta imagen.") from exc
    if image is None:
        raise HTTPException(404, "Imagen no disponible en esta conversación.")
    return Response(image, media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Cross-Origin-Resource-Policy": "same-origin",
    })


@app.get("/api/chat/attachments/{file_id}/preview")
async def api_attachment_preview(file_id: AttachmentKey, request: Request, small: bool = False, general: bool=False):
    return await chat_preview(file_id, attachment_owner(request), small, general)


@app.get("/api/chat/deliveries/{file_id}/preview")
async def api_delivery_preview(file_id: AttachmentKey, small: bool = False, general: bool=False):
    return await chat_preview(file_id, None, small, general)


@app.get("/api/chat/deliveries/{file_id}/file")
async def api_chat_delivery(file_id: AttachmentKey, general: bool=False):
    pid = chat_access.GENERAL if general else hub.active_project()["id"]
    file = await asyncio.to_thread(db.read_delivery, pid, file_id)
    if file is None:
        raise HTTPException(404, "Archivo no disponible en esta conversación.")
    # Never render worker-supplied HTML or SVG on the Swarm origin.
    return attachment_response({**file, "media_type": "application/octet-stream"})


@app.get("/api/chat/attachments/{file_id}/file")
async def api_chat_attachment_file(file_id: AttachmentKey, request: Request, general: bool=False):
    file = db.read_attachment(file_id, owner=attachment_owner(request))
    if file is None:
        raise HTTPException(404, "Adjunto no disponible.")
    return attachment_response(file)


@app.get("/api/missions/{mission_id}/attachments/{file_id}")
async def api_mission_attachment(mission_id: str, file_id: AttachmentKey, request: Request):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Se requiere una credencial de unidad.")
    return attachment_response(hub.coordinator.download_attachment(token, mission_id, file_id))


async def _capture_pc_screenshot() -> tuple[str, bytes]:
    from routers.pc_tools import capture_pc_screenshot

    return await capture_pc_screenshot()


@app.post("/api/chat")
async def api_chat_send(req: ChatReq, request: Request = None) -> dict[str, Any]:
    project = hub.active_project()
    if req.project_id == chat_access.GENERAL or (req.project_id is None and req.mode=="chat"):
        if req.mode!="chat":
            raise HTTPException(422,"El chat general no admite misiones.")
        project=chat_access.scope()
        req=req.model_copy(update={"project_id":chat_access.GENERAL})
    if req.project_id != project["id"]:
        raise HTTPException(409, "El proyecto activo cambió. Revisa el borrador.")
    if req.thread_id != odyssey_store.active(project["id"]):
        raise HTTPException(409, "El hilo activo cambió. Revisa el borrador.")
    if req.images:
        raise HTTPException(422, "Vuelve a seleccionar las imágenes en el compositor.")
    if req.action == "message" and req.message.strip().lower() in ("/captura", "/screenshot"):
        name, png = await _capture_pc_screenshot()
        pid, tid = project["id"], req.thread_id
        user_msg = db.add_chat_message({
            "id": uuid.uuid4().hex, "project_id": pid, "thread_id": tid,
            "role": "user", "model": "", "slot_id": None,
            "cognitive_mode": "CHAT", "content": req.message.strip(), "images": [], "sources": [],
        })
        reply_msg = db.add_chat_message({
            "id": uuid.uuid4().hex, "project_id": pid, "thread_id": tid,
            "role": "leader", "model": "Captura PC", "slot_id": None,
            "cognitive_mode": "CHAT", "content": f"Captura actual del escritorio (`{name}`).", "images": [], "sources": [],
        }, deliveries=[{"name": name, "media_type": "image/png", "content": png}])
        await hub.broadcast({"type": "chat", "message": user_msg})
        await hub.broadcast({"type": "chat", "message": reply_msg})
        await hub.broadcast({"type": "state", "state": hub.snapshot()})
        return {"ok": True, "captured": True, "file": name}
    if req.attachment_ids or req.send_key:
        return await hub.coordinator.submit(project, req, owner=attachment_owner(request))
    return await hub.coordinator.submit(project, req)


@app.post("/api/orchestration/resume")
async def resume_mission(req: MissionActionReq, request: Request):
    attachment_owner(request)
    project = hub.active_project()
    if req.project_id != project["id"]:
        raise HTTPException(409,"El proyecto activo cambió.")
    return await hub.coordinator.resume(project,req.thread_id,req.plan_id,req.revision)


@app.post("/api/orchestration/rollback")
async def rollback_mission(req: MissionActionReq, request: Request):
    attachment_owner(request)
    project = hub.active_project()
    if req.project_id != project["id"] or any(rt.status=="running" for rt in hub.runtimes.values()):
        raise HTTPException(409,"Comprueba el proyecto activo y espera a que terminen las tareas.")
    return await hub.coordinator.rollback(project,req.thread_id,req.plan_id,req.revision)


@app.post("/api/orchestration/cancel")
async def api_cancel_plan(req: CancelReq):
    if req.project_id not in (chat_access.GENERAL,hub.active_project()["id"]):
        raise HTTPException(409, "El proyecto activo cambió.")
    return await hub.coordinator.cancel(req.project_id)


@app.post("/api/chat/pin-decision")
async def api_chat_pin_decision(req: PinDecisionReq) -> dict[str, Any]:
    proj = hub.active_project()
    docs = docs_ops.read_all_docs(proj["id"])
    cur = (docs.get("DECISIONS.md") or "").rstrip()
    ts = time.strftime("%Y-%m-%d %H:%M")
    entry = f"\n\n## {ts} · {req.title.strip()}\n{req.content.strip()}\n"
    res = docs_ops.write_doc(proj["id"], "DECISIONS.md", cur + entry)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return res


@app.delete("/api/chat")
async def api_chat_clear(project_id: str | None = None, thread_id: str = "main") -> dict[str, Any]:
    proj = chat_access.scope() if project_id==chat_access.GENERAL else hub.active_project()
    if project_id not in (None,proj["id"]) or thread_id != odyssey_store.active(proj["id"]):
        raise HTTPException(409, "El hilo activo cambió.")
    current = await odyssey_api.select_thread(hub, proj["id"], "new",
        agent_id=odyssey_store.thread_agent(proj["id"], thread_id))
    return {"ok": True, "active": current}


@app.get("/api/state")
async def api_state() -> dict[str, Any]:
    return hub.snapshot()


@app.get("/api/usage/phases")
async def api_usage_phases(project_id: str | None = None, mission_id: str | None = None):
    import mission_insights
    import usage_meter
    data=await asyncio.to_thread(usage_meter.summary, project_id, mission_id)
    if project_id and not mission_id:
        data["performance"]=await asyncio.to_thread(mission_insights.stats,project_id)
    return data


@app.post("/api/auth/refresh")
async def api_refresh_auth(slot_id: int | None = None) -> dict[str, Any]:
    await hub.refresh_auth(slot_id)
    return {"ok": True, "slots": {k: v.auth for k, v in hub.runtimes.items()}}


@app.post("/api/settings")
async def api_settings(req: SettingsReq) -> dict[str, Any]:
    if req.theme is not None:
        hub.config["theme"] = req.theme
    if req.default_cwd is not None:
        hub.config["default_cwd"] = req.default_cwd
    if req.quality_gates is not None:
        hub.config["quality_gates"] = [g.strip() for g in req.quality_gates if g.strip()]
    if req.opencode_go_monthly_usd is not None:
        hub.config["opencode_go_monthly_usd"] = max(5.0, min(1000.0, float(req.opencode_go_monthly_usd)))
    save_config(hub.config)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "config": hub.config}


@app.get("/api/opencode/usage")
async def api_opencode_usage() -> dict[str, Any]:
    budget = float(hub.config.get("opencode_go_monthly_usd") or 60.0)
    return await asyncio.to_thread(opencode_ops.read_opencode_go_usage, monthly_budget_usd=budget)


@app.post("/api/branding")
async def api_branding(req: BrandingReq) -> dict[str, Any]:
    branding = dict(hub.config.get("branding") or DEFAULT_BRANDING)
    for key in ("app_name", "app_subtitle", "user_name", "supervisor_name", "supervisor_handle"):
        val = getattr(req, key)
        if val is not None and val.strip():
            cleaned = val.strip()[:60]
            if key == "supervisor_handle":
                cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "", cleaned.lstrip("@")).lower() or "antigravity"
            branding[key] = cleaned
    hub.config["branding"] = branding
    save_config(hub.config)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "branding": branding}


@app.get("/api/uploads/{fname}")
async def api_get_upload(fname: str) -> FileResponse:
    target = (UPLOADS_DIR / fname).resolve()
    if (not re.fullmatch(r"img-[0-9]+-[a-f0-9]{6}\.(jpg|png|webp)", fname)
            or target.parent != UPLOADS_DIR.resolve() or not target.is_file()):
        raise HTTPException(status_code=404, detail="Imagen no encontrada")
    return FileResponse(target)


@app.patch("/api/branding/claude")
async def update_claude_identity(req: ClaudeIdentityReq) -> dict[str, Any]:
    handle = req.handle.removeprefix("@").lower()
    if not re.fullmatch(r"[a-z0-9_-]{1,64}", handle):
        raise HTTPException(422, "Usa letras sin acentos, números, guion o guion bajo para el alias.")
    if any(handle == slot.get("handle") for slot in hub.config["slots"]) or handle == hub.config.get("branding", {}).get("supervisor_handle"):
        raise HTTPException(409, "Este alias ya está en uso.")
    agent_registry.check_handle(hub, handle, chat_access.CLAUDE)
    identity = {"name": req.name, "handle": handle, "role": req.role}
    save_config({**hub.config, "claude_identity": identity})
    hub.config["claude_identity"] = identity
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "slot": chat_access.claude_identity(hub)}


def _mount_routers() -> None:
    import routers

    routers.mount_all(app, sys.modules[__name__])


_mount_routers()


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=64)
    queue.put_nowait(json.dumps({"type": "state", "state": hub.snapshot()}, ensure_ascii=False))
    hub.clients[ws] = queue

    async def send() -> None:
        try:
            while ws in hub.clients:
                message = await queue.get()
                async with asyncio.timeout(5):
                    await ws.send_text(message)
        except TimeoutError:
            pass
        # Never skip messages silently on a congested connection.
        async with asyncio.timeout(2):
            await ws.close(code=1013)

    async def receive() -> None:
        while True:
            await ws.receive_text()

    tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (WebSocketDisconnect, OSError, TimeoutError):
        pass
    finally:
        hub.clients.pop(ws, None)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="127.0.0.1", port=7700, reload=False)
