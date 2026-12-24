"""Modular FastAPI routers extracted from server.py."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, FastAPI

from routers import kanban, library, pc_tools, projects, slots, supervisor

__all__ = ["kanban", "library", "mount_all", "pc_tools", "projects", "slots", "supervisor"]


def _attach_flat(app: FastAPI, srv: Any, router: APIRouter) -> None:
    """Attach router routes directly onto app.router so app.routes stays flat, and re-export handlers on srv."""
    for route in router.routes:
        app.router.routes.append(route)
        endpoint = getattr(route, "endpoint", None)
        if endpoint is not None and getattr(endpoint, "__name__", "").startswith("api_"):
            setattr(srv, endpoint.__name__, endpoint)


def mount_all(app: FastAPI, srv: Any) -> None:
    for mod in (pc_tools, projects, supervisor, library, kanban, slots):
        _attach_flat(app, srv, mod.build_router(srv))
