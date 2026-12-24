"""Project management, folder browser, project docs and custom theme routes."""

import re
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from models import CustomThemeReq, DocWriteReq, ProjectCreateReq, ProjectPatchReq


def build_router(srv: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/projects")
    async def api_projects_list() -> dict[str, Any]:
        return {"active": srv.hub.active_project(), "projects": srv.db.list_projects()}

    @router.get("/api/fs/list")
    async def api_fs_list(path: str = "", show_hidden: bool = False) -> dict[str, Any]:
        """Read-only folder browser for picking any project directory."""
        home = Path.home()
        raw = (path or "").strip()
        target = Path(raw).expanduser() if raw else home
        try:
            target = target.resolve()
        except OSError:
            target = home
        if not target.exists() or not target.is_dir():
            target = target.parent if target.parent.exists() and target.parent.is_dir() else home

        dirs: list[dict[str, str]] = []
        try:
            entries = sorted(target.iterdir(), key=lambda p: p.name.lower())
            for p in entries:
                if not p.is_dir():
                    continue
                if not show_hidden and p.name.startswith("."):
                    continue
                dirs.append({"name": p.name, "path": str(p)})
                if len(dirs) >= 120:
                    break
        except PermissionError:
            pass

        shortcuts = [
            {"label": "Esta app (Swarm)", "path": str(srv.APP_DIR)},
            {"label": "Home (~)", "path": str(home)},
            {"label": "Proyectos", "path": str(home / "proyectos")},
            {"label": "Documents", "path": str(home / "Documents")},
        ]
        return {
            "current": str(target),
            "parent": str(target.parent) if target.parent != target else "",
            "dirs": dirs,
            "shortcuts": shortcuts,
        }

    @router.post("/api/projects")
    async def api_projects_create(req: ProjectCreateReq) -> dict[str, Any]:
        target_path = Path(req.cwd.strip()).expanduser()
        if target_path.exists() and not target_path.is_dir():
            raise HTTPException(status_code=400, detail="La ruta indicada es un archivo, no una carpeta")
        if not target_path.exists() and req.create_dir:
            try:
                target_path.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise HTTPException(status_code=400, detail=f"No se pudo crear la carpeta: {exc}") from exc

        slug = re.sub(r"[^a-z0-9-]+", "-", req.name.strip().lower()).strip("-") or uuid.uuid4().hex[:6]
        if srv.db.get_project(slug):
            slug = f"{slug}-{uuid.uuid4().hex[:4]}"
        proj = srv.db.upsert_project(
            {
                "id": slug,
                "name": req.name.strip(),
                "cwd": str(target_path),
                "quality_gates": [g.strip() for g in req.quality_gates if g.strip()],
                "inject_context": req.inject_context,
            }
        )
        srv.hub.config["active_project_id"] = proj["id"]
        srv.hub.config["default_cwd"] = proj["cwd"]
        srv.hub.config["quality_gates"] = proj["quality_gates"]
        srv.save_config(srv.hub.config)
        srv.docs_ops.project_docs_dir(proj["id"])
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return proj

    @router.post("/api/projects/{project_id}/select")
    async def api_projects_select(project_id: str) -> dict[str, Any]:
        proj = srv.db.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        srv.hub.config["active_project_id"] = proj["id"]
        srv.hub.config["default_cwd"] = proj["cwd"]
        srv.hub.config["quality_gates"] = proj["quality_gates"]
        srv.save_config(srv.hub.config)
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True, "active": proj}

    @router.patch("/api/projects/{project_id}")
    async def api_projects_patch(project_id: str, req: ProjectPatchReq) -> dict[str, Any]:
        proj = srv.db.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Proyecto no encontrado")
        if req.name is not None:
            proj["name"] = req.name.strip()
        if req.cwd is not None and srv.hub.coordinator.active(project_id) and req.cwd != proj["cwd"]:
            raise HTTPException(409, "No cambies de carpeta durante una misión.")
        if req.cwd is not None:
            proj["cwd"] = str(Path(req.cwd).expanduser())
        if req.quality_gates is not None:
            proj["quality_gates"] = [g.strip() for g in req.quality_gates if g.strip()]
        if req.inject_context is not None:
            proj["inject_context"] = req.inject_context
        updated = srv.db.upsert_project(proj)
        if srv.hub.config.get("active_project_id") == project_id:
            srv.hub.config["default_cwd"] = updated["cwd"]
            srv.hub.config["quality_gates"] = updated["quality_gates"]
            srv.save_config(srv.hub.config)
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return updated

    @router.delete("/api/projects/{project_id}")
    async def api_projects_delete(project_id: str) -> dict[str, Any]:
        if project_id == srv.db.DEFAULT_PROJECT_ID:
            raise HTTPException(status_code=400, detail="No se puede borrar el proyecto base")
        if srv.hub.coordinator.active(project_id):
            raise HTTPException(409, "Cancela la misión antes de borrar el proyecto.")
        srv.hub.coordinator.flows.pop(project_id, None)
        srv.db.delete_project(project_id)
        if srv.hub.config.get("active_project_id") == project_id:
            srv.hub.config["active_project_id"] = srv.db.DEFAULT_PROJECT_ID
            srv.save_config(srv.hub.config)
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True}

    @router.get("/api/docs")
    async def api_docs_read() -> dict[str, Any]:
        proj = srv.hub.active_project()
        return {
            "project_id": proj["id"],
            "inject_context": proj["inject_context"],
            "docs": srv.docs_ops.read_all_docs(proj["id"]),
        }

    @router.post("/api/docs")
    async def api_docs_write(req: DocWriteReq) -> dict[str, Any]:
        proj = srv.hub.active_project()
        try:
            res = srv.docs_ops.write_doc(proj["id"], req.doc_name, req.content)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return res

    @router.post("/api/theme/custom")
    async def api_custom_theme(req: CustomThemeReq) -> dict[str, Any]:
        allowed = {"accent", "accent2", "bgCanvas", "radiusPanel", "scrimOpacity"}
        cleaned = {k: str(v).strip() for k, v in (req.overrides or {}).items() if k in allowed and str(v).strip()}
        srv.hub.config["custom_theme"] = cleaned
        srv.save_config(srv.hub.config)
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True, "custom_theme": cleaned}

    return router
