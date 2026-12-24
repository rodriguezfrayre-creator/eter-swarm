"""Format policy and access checks for Studio mission attachments."""
from __future__ import annotations

import re
import zlib
from pathlib import PurePosixPath
from xml.parsers.expat import ExpatError
from zipfile import BadZipFile

from fastapi import HTTPException

import db
from chat_documents import describe as _describe
from chat_documents import validate_document

MAX_BYTES = 12 * 1024 * 1024
MAX_FILES = 8
TTL = 24 * 60 * 60
FORMATS = {
    ".zip": "application/zip",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".json": "application/json",
    ".html": "text/html",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tiff": "image/tiff",
    ".tif": "image/tiff",
    ".ico": "image/x-icon",
}


def policy():
    return {"formats": FORMATS, "max_bytes": MAX_BYTES, "max_files": MAX_FILES}


def filename(value):
    if (not value or len(value) > 200 or value in (".", "..")
            or re.search(r'[/\\\x00-\x1f\x7f]', value)):
        raise HTTPException(422, "Nombre de adjunto inválido.")
    if PurePosixPath(value).suffix.lower() not in FORMATS:
        raise HTTPException(415, "Formato de adjunto no admitido.")
    return value


def media_type(name, data):
    mime = FORMATS[PurePosixPath(name).suffix.lower()]
    try:
        if mime == "text/plain":
            data.decode("utf-8")
            if b"\x00" in data:
                raise ValueError
        elif not mime.startswith("image/"):
            validate_document(PurePosixPath(name).suffix.lower(), data, MAX_BYTES)
        elif not {
            "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"),
            "image/jpeg": data.startswith(b"\xff\xd8\xff"),
            "image/webp": data.startswith(b"RIFF") and data[8:12] == b"WEBP",
            "image/gif": data.startswith((b"GIF87a", b"GIF89a")),
            "image/bmp": data.startswith(b"BM"),
            "image/tiff": data.startswith((b"II*\x00", b"MM\x00*")),
            "image/x-icon": data.startswith(b"\x00\x00\x01\x00"),
        }[mime]:
            raise ValueError
    except (ValueError, BadZipFile, NotImplementedError, RecursionError, ExpatError, zlib.error, OSError) as exc:
        raise HTTPException(415, "El contenido no coincide con el formato admitido.") from exc
    return mime


def describe(file: dict) -> str:
    """Return a bounded, read-only preview of an attachment."""
    return _describe(file, media_type, MAX_BYTES)


def download_for_unit(project_id, mission_id, task_id, slot_id, file_id):
    """Authorize against the current persisted assignment on every read."""
    with db.connection_scope():
        flow = db.read_flow(project_id)
        plan = (flow or {}).get("plan") or {}
        authorized = (
            flow and flow["state"] == "EXECUTING" and plan.get("plan_id") == mission_id
            and flow["approved"] == [mission_id, flow["revision"]]
            and any(t["task_id"] == task_id and t["status"] == "working"
                    and flow["roles"].get(t["role"]) == slot_id for t in plan["tasks"])
        )
        if not authorized:
            raise HTTPException(403, "La unidad no tiene acceso a esta misión.")
        row = db.read_attachment(file_id, project_id=project_id, mission_id=mission_id)
        if row is None:
            raise HTTPException(404, "Adjunto de misión no disponible.")
        return row
