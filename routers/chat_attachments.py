"""Chat attachment sessions, uploads, previews, deliveries and mission attachment downloads."""

import asyncio
import hashlib
import re
import secrets
import uuid
from typing import Any
from urllib.parse import quote, unquote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

import attachments
import chat_access
import chat_media
import db
from config import ATTACHMENT_COOKIE
from models import AttachmentKey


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

    return router
