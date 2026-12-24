"""Chat, mentions, attachments, deliveries and mission orchestration routes."""

import asyncio
import hashlib
import re
import secrets
import time
import uuid
from typing import Any
from urllib.parse import quote, unquote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

import attachments
import chat_access
import chat_media
import db
import docs_ops
import odyssey_api
import odyssey_store
import studio_references
from config import ATTACHMENT_COOKIE, MENTION_RE
from models import (
    AttachmentKey,
    CancelReq,
    ChatReq,
    MissionActionReq,
    PinDecisionReq,
)
from routers import pc_tools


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
        sup_first = (
            re.sub(r"[^a-z0-9_-]+", "", (branding.get("supervisor_name") or "").split()[0].lower())
            if branding.get("supervisor_name")
            else ""
        )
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


def attachment_owner(request: Request | None):
    token = request.cookies.get(ATTACHMENT_COOKIE, "") if request else ""
    if re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        owner = hashlib.sha256(token.encode()).hexdigest()
        if db.has_attachment_session(owner):
            return owner
    raise HTTPException(401, "Abre una sesión del compositor para usar adjuntos.")


def attachment_response(file):
    return Response(
        file["content"],
        media_type=file["media_type"],
        headers={
            "Content-Security-Policy": "sandbox; default-src 'none'",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(file["name"], safe=""),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def build_router(srv: Any) -> APIRouter:
    router = APIRouter()

    async def chat_preview(file_id, owner, small, general=False):
        try:
            image = await chat_media.preview(
                chat_access.GENERAL if general else srv.hub.active_project()["id"],
                file_id,
                owner,
                small,
            )
        except ValueError as exc:
            raise HTTPException(415, "No se puede mostrar esta imagen.") from exc
        if image is None:
            raise HTTPException(404, "Imagen no disponible en esta conversación.")
        return Response(
            image,
            media_type="image/jpeg",
            headers={
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin",
            },
        )

    @router.get("/")
    async def index() -> FileResponse:
        return FileResponse(srv.STATIC_DIR / "index.html")

    @router.get("/api/chat/{message_id}/content")
    async def api_chat_content(message_id: str, project_id: str) -> dict[str, str]:
        if project_id not in (chat_access.GENERAL, srv.hub.active_project()["id"]):
            raise HTTPException(409, "El proyecto activo cambió")
        content = db.chat_content(project_id, message_id)
        if content is None:
            raise HTTPException(404, "Mensaje no disponible")
        return {"content": content}

    @router.get("/api/chat/models/{sid}")
    async def chat_models(sid: int):
        return {"models": await chat_access.model_options(srv.hub, sid)}

    @router.get("/api/chat/studio/references/{code}")
    async def reference_sample(code: str, small: bool = False):
        image = await studio_references.sample(code, small)
        if not image:
            raise HTTPException(404, "No se pudo cargar esta referencia.")
        return Response(
            image,
            media_type="image/jpeg",
            headers={
                "Cache-Control": "private, max-age=3600",
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": f'inline; filename="Referencia-{code}.jpg"',
            },
        )

    @router.post("/api/chat/attachment-session")
    async def api_attachment_session(request: Request, response: Response):
        origin = request.headers.get("origin")
        if request.headers.get("x-swarm-session") != "studio" or (
            origin and origin != f"{request.url.scheme}://{request.url.netloc}"
        ):
            raise HTTPException(403, "Origen de sesión inválido.")
        try:
            attachment_owner(request)
        except HTTPException:
            token = secrets.token_urlsafe(32)
            db.add_attachment_session(hashlib.sha256(token.encode()).hexdigest())
            response.set_cookie(
                ATTACHMENT_COOKIE,
                token,
                httponly=True,
                samesite="strict",
                secure=request.url.scheme == "https",
                max_age=30 * attachments.TTL,
            )
        response.headers["Cache-Control"] = "no-store"
        return attachments.policy()

    @router.put("/api/chat/attachments/{upload_key}")
    async def api_put_attachment(upload_key: AttachmentKey, project_id: str, request: Request):
        owner = attachment_owner(request)
        if project_id not in (chat_access.GENERAL, srv.hub.active_project()["id"]):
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
            return db.store_attachment(
                file_id=uuid.uuid4().hex,
                project_id=project_id,
                owner=owner,
                upload_key=upload_key,
                name=name,
                media_type=mime,
                content=data,
                ttl=attachments.TTL,
                quota=3 * attachments.MAX_FILES,
            )
        except (ValueError, OverflowError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.delete("/api/chat/attachments/{upload_key}")
    async def api_discard_attachment(upload_key: AttachmentKey, project_id: str, request: Request):
        db.discard_attachment(project_id, attachment_owner(request), upload_key)
        return {"ok": True}

    @router.get("/api/chat/attachments/{file_id}/preview")
    async def api_attachment_preview(
        file_id: AttachmentKey, request: Request, small: bool = False, general: bool = False
    ):
        return await chat_preview(file_id, attachment_owner(request), small, general)

    @router.get("/api/chat/deliveries/{file_id}/preview")
    async def api_delivery_preview(file_id: AttachmentKey, small: bool = False, general: bool = False):
        return await chat_preview(file_id, None, small, general)

    @router.get("/api/chat/deliveries/{file_id}/file")
    async def api_chat_delivery(file_id: AttachmentKey, general: bool = False):
        pid = chat_access.GENERAL if general else srv.hub.active_project()["id"]
        file = await asyncio.to_thread(db.read_delivery, pid, file_id)
        if file is None:
            raise HTTPException(404, "Archivo no disponible en esta conversación.")
        # Never render worker-supplied HTML or SVG on the Swarm origin.
        return attachment_response({**file, "media_type": "application/octet-stream"})

    @router.get("/api/chat/attachments/{file_id}/file")
    async def api_chat_attachment_file(file_id: AttachmentKey, request: Request, general: bool = False):
        file = db.read_attachment(file_id, owner=attachment_owner(request))
        if file is None:
            raise HTTPException(404, "Adjunto no disponible.")
        return attachment_response(file)

    @router.get("/api/missions/{mission_id}/attachments/{file_id}")
    async def api_mission_attachment(mission_id: str, file_id: AttachmentKey, request: Request):
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(401, "Se requiere una credencial de unidad.")
        return attachment_response(srv.hub.coordinator.download_attachment(token, mission_id, file_id))

    @router.post("/api/chat")
    async def api_chat_send(req: ChatReq, request: Request = None) -> dict[str, Any]:
        project = srv.hub.active_project()
        if req.project_id == chat_access.GENERAL or (req.project_id is None and req.mode == "chat"):
            if req.mode != "chat":
                raise HTTPException(422, "El chat general no admite misiones.")
            project = chat_access.scope()
            req = req.model_copy(update={"project_id": chat_access.GENERAL})
        if req.project_id != project["id"]:
            raise HTTPException(409, "El proyecto activo cambió. Revisa el borrador.")
        if req.thread_id != odyssey_store.active(project["id"]):
            raise HTTPException(409, "El hilo activo cambió. Revisa el borrador.")
        if req.images:
            raise HTTPException(422, "Vuelve a seleccionar las imágenes en el compositor.")
        if req.action == "message" and req.message.strip().lower() in ("/captura", "/screenshot"):
            name, png = await pc_tools.capture_pc_screenshot()
            pid, tid = project["id"], req.thread_id
            user_msg = db.add_chat_message(
                {
                    "id": uuid.uuid4().hex,
                    "project_id": pid,
                    "thread_id": tid,
                    "role": "user",
                    "model": "",
                    "slot_id": None,
                    "cognitive_mode": "CHAT",
                    "content": req.message.strip(),
                    "images": [],
                    "sources": [],
                }
            )
            reply_msg = db.add_chat_message(
                {
                    "id": uuid.uuid4().hex,
                    "project_id": pid,
                    "thread_id": tid,
                    "role": "leader",
                    "model": "Captura PC",
                    "slot_id": None,
                    "cognitive_mode": "CHAT",
                    "content": f"Captura actual del escritorio (`{name}`).",
                    "images": [],
                    "sources": [],
                },
                deliveries=[{"name": name, "media_type": "image/png", "content": png}],
            )
            await srv.hub.broadcast({"type": "chat", "message": user_msg})
            await srv.hub.broadcast({"type": "chat", "message": reply_msg})
            await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
            return {"ok": True, "captured": True, "file": name}
        if req.attachment_ids or req.send_key:
            return await srv.hub.coordinator.submit(project, req, owner=attachment_owner(request))
        return await srv.hub.coordinator.submit(project, req)

    @router.post("/api/orchestration/resume")
    async def resume_mission(req: MissionActionReq, request: Request):
        attachment_owner(request)
        project = srv.hub.active_project()
        if req.project_id != project["id"]:
            raise HTTPException(409, "El proyecto activo cambió.")
        return await srv.hub.coordinator.resume(project, req.thread_id, req.plan_id, req.revision)

    @router.post("/api/orchestration/rollback")
    async def rollback_mission(req: MissionActionReq, request: Request):
        attachment_owner(request)
        project = srv.hub.active_project()
        if req.project_id != project["id"] or any(rt.status == "running" for rt in srv.hub.runtimes.values()):
            raise HTTPException(409, "Comprueba el proyecto activo y espera a que terminen las tareas.")
        return await srv.hub.coordinator.rollback(project, req.thread_id, req.plan_id, req.revision)

    @router.post("/api/orchestration/cancel")
    async def api_cancel_plan(req: CancelReq):
        if req.project_id not in (chat_access.GENERAL, srv.hub.active_project()["id"]):
            raise HTTPException(409, "El proyecto activo cambió.")
        return await srv.hub.coordinator.cancel(req.project_id)

    @router.post("/api/chat/pin-decision")
    async def api_chat_pin_decision(req: PinDecisionReq) -> dict[str, Any]:
        proj = srv.hub.active_project()
        docs = docs_ops.read_all_docs(proj["id"])
        cur = (docs.get("DECISIONS.md") or "").rstrip()
        ts = time.strftime("%Y-%m-%d %H:%M")
        entry = f"\n\n## {ts} · {req.title.strip()}\n{req.content.strip()}\n"
        res = docs_ops.write_doc(proj["id"], "DECISIONS.md", cur + entry)
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return res

    @router.delete("/api/chat")
    async def api_chat_clear(project_id: str | None = None, thread_id: str = "main") -> dict[str, Any]:
        proj = chat_access.scope() if project_id == chat_access.GENERAL else srv.hub.active_project()
        if project_id not in (None, proj["id"]) or thread_id != odyssey_store.active(proj["id"]):
            raise HTTPException(409, "El hilo activo cambió.")
        current = await odyssey_api.select_thread(
            srv.hub,
            proj["id"],
            "new",
            agent_id=odyssey_store.thread_agent(proj["id"], thread_id),
        )
        return {"ok": True, "active": current}

    return router
