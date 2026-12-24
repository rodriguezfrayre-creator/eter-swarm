"""Kanban task board routes."""

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException

from models import KanbanCreateReq, KanbanPatchReq


def build_router(srv: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/kanban")
    async def api_kanban_list() -> dict[str, Any]:
        proj = srv.hub.active_project()
        return {"tasks": srv.db.list_kanban(project_id=proj["id"])}

    @router.post("/api/kanban")
    async def api_kanban_create(req: KanbanCreateReq) -> dict[str, Any]:
        proj = srv.hub.active_project()
        task = srv.db.upsert_kanban(
            {
                "id": uuid.uuid4().hex[:8],
                "project_id": proj["id"],
                "title": req.title.strip(),
                "prompt": req.prompt.strip(),
                "column_name": "backlog",
                "slot_id": req.slot_id,
                "depends_on": (req.depends_on or "").strip(),
                "cwd": req.cwd or proj["cwd"],
                "use_worktree": 1 if req.use_worktree else 0,
                "run_id": None,
            }
        )
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return task

    @router.patch("/api/kanban/{task_id}")
    async def api_kanban_patch(task_id: str, req: KanbanPatchReq) -> dict[str, Any]:
        updates = {k: v for k, v in req.model_dump().items() if v is not None}
        task = srv.db.update_kanban_fields(task_id, **updates)
        if not task:
            raise HTTPException(status_code=404, detail="Tarea no encontrada")
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return task

    @router.delete("/api/kanban/{task_id}")
    async def api_kanban_delete(task_id: str) -> dict[str, Any]:
        srv.db.delete_kanban(task_id)
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True}

    return router
