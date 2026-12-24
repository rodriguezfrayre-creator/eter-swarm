"""Modular FastAPI routers extracted from server.py."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, FastAPI

from routers import (
    chat,
    chat_attachments,
    kanban,
    library,
    pc_tools,
    projects,
    slots,
    supervisor,
    system,
    ws,
)

__all__ = [
    "chat",
    "chat_attachments",
    "kanban",
    "library",
    "mount_all",
    "pc_tools",
    "projects",
    "slots",
    "supervisor",
    "system",
    "ws",
]


def _attach_flat(app: FastAPI, srv: Any, router: APIRouter) -> None:
    """Attach router routes directly onto app.router so app.routes stays flat, and re-export handlers on srv."""
    for route in router.routes:
        app.router.routes.append(route)
        endpoint = getattr(route, "endpoint", None)
        name = getattr(endpoint, "__name__", "")
        if endpoint is not None and name and not hasattr(srv, name):
            setattr(srv, name, endpoint)


def mount_all(app: FastAPI, srv: Any) -> None:
    for mod in (system, chat, chat_attachments, pc_tools, projects, supervisor, library, kanban, slots, ws):
        _attach_flat(app, srv, mod.build_router(srv))
