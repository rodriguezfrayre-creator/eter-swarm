"""PC utility endpoints (e.g., instant Wayland desktop screenshot via grim)."""

from __future__ import annotations

import asyncio
import shutil
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Response


async def capture_pc_screenshot() -> tuple[str, bytes]:
    grim = shutil.which("grim")
    if not grim:
        raise HTTPException(503, "grim no está instalado para capturar la pantalla.")
    proc = await asyncio.create_subprocess_exec(
        grim, "-t", "png", "-",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=8)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise HTTPException(504, "Tiempo agotado al capturar la pantalla.") from None
    if proc.returncode != 0 or not out:
        detail = (err or b"").decode(errors="ignore").strip()[:160] or "Error al ejecutar grim."
        raise HTTPException(503, f"No pude capturar la pantalla: {detail}")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"captura-pc-{stamp}.png", out


def build_router(srv: Any) -> APIRouter:
    router = APIRouter()

    @router.post("/api/pc/screenshot")
    async def api_pc_screenshot() -> Response:
        name, png = await capture_pc_screenshot()
        return Response(
            content=png,
            media_type="image/png",
            headers={"Content-Disposition": f'inline; filename="{name}"'},
        )

    return router
