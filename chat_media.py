"""Bounded raster previews and read-only input for a single chat turn."""
import asyncio
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

import attachments
import db

# Limit concurrent decodes on the desktop. Raw images never enter the websocket.
_decode_slots = asyncio.Semaphore(2)
_FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF", "ICO")
_MAX_PIXELS = 32_000_000
_MAX_TEXT = 36_000


def raster(data: bytes, edge: int) -> bytes:
    try:
        with Image.open(BytesIO(data), formats=_FORMATS) as src:
            if src.width * src.height > _MAX_PIXELS or max(src.size) > 16384:
                raise ValueError("La imagen supera el límite de resolución.")
            src.thumbnail((edge, edge), Image.Resampling.LANCZOS)
            img = ImageOps.exif_transpose(src)
            if img.has_transparency_data:
                rgba = img.convert("RGBA")
                img = Image.new("RGB", rgba.size, "white")
                img.paste(rgba, mask=rgba.getchannel("A"))
            else:
                img = img.convert("RGB")
            buf = BytesIO()
            img.save(buf, "JPEG", quality=90, optimize=False)
            return buf.getvalue()
    except (Image.DecompressionBombError, OSError, SyntaxError, OverflowError, TypeError) as exc:
        raise ValueError("No se pudo leer la imagen.") from exc


def _preview(pid, file_id, owner, edge):
    if owner:
        file = db.read_attachment(file_id, owner=owner)
        if not file or file["project_id"] != pid:
            return None
        with db._conn() as con:
            if not con.execute(
                "SELECT 1 FROM chat_messages WHERE id=? AND project_id=? AND thread_id=?",
                (file["message_id"], pid, db.active_thread(con, pid)),
            ).fetchone():
                return None
    else:
        file = db.read_delivery(pid, file_id)
    if not file or not attachments.FORMATS.get(Path(file["name"]).suffix.lower(), "").startswith("image/"):
        return None
    return raster(file["content"], edge)


async def preview(pid, file_id, owner, small):
    async with _decode_slots:
        return await asyncio.to_thread(_preview, pid, file_id, owner, 512 if small else 2048)


def _inputs(pid, mission_id, ids):
    images, documents = [], []
    remaining = _MAX_TEXT
    for file_id in ids:
        file = db.read_attachment(file_id, project_id=pid, mission_id=mission_id)
        if not file:
            raise ValueError("El archivo ya no está disponible. Vuelve a adjuntarlo.")
        name = file["name"]
        info = {"name": name, "media_type": file["media_type"]}
        if file["media_type"].startswith("image/"):
            try:
                data = raster(file["content"], 1600)
            except ValueError as exc:
                raise ValueError(f"No pude abrir {name}. Prueba convertirla a JPG o PNG.") from exc
            images.append({"id": file_id, "name": "image.jpg", "content": data})
            info["image_number"] = len(images)
        elif remaining:
            text = attachments.describe(file)
            info["text"] = text[:remaining]
            if len(text) > remaining:
                info["truncated"] = True
            remaining -= len(info["text"])
        else:
            info["notice"] = "Sin leer. Se alcanzó el límite de texto de este mensaje."
        documents.append(info)
    return documents, images


async def inputs(pid, mission_id, ids):
    async with _decode_slots:
        return await asyncio.to_thread(_inputs, pid, mission_id, ids)
