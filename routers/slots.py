"""Slot management, preview, quality-gates, diff and worktree routes."""

import asyncio
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from models import ApplyPatchReq, PreviewStartReq, SlotUpdateReq


def build_router(srv: Any) -> APIRouter:
    router = APIRouter()

    @router.post("/api/slots/{slot_id}/preview/start")
    async def api_preview_start(slot_id: int, req: PreviewStartReq | None = None) -> dict[str, Any]:
        rt = srv.hub.runtimes.get(slot_id)
        if not rt:
            raise HTTPException(status_code=404, detail="Slot no existe")
        proj = srv.hub.active_project()
        target = rt.worktree_path if rt.project_id == proj["id"] and rt.worktree_path else proj["cwd"]
        try:
            info = srv.hub.previews.start(slot_id, target, command=req.command if req else None)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (RuntimeError, OSError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return info

    @router.post("/api/slots/{slot_id}/preview/stop")
    async def api_preview_stop(slot_id: int) -> dict[str, Any]:
        info = srv.hub.previews.stop(slot_id)
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return info

    @router.patch("/api/slots/{slot_id}")
    async def api_update_slot(slot_id: int, req: SlotUpdateReq) -> dict[str, Any]:
        scfg = srv.hub.get_slot_cfg(slot_id)
        if req.handle and srv.agent_registry.agents(srv.hub):
            srv.agent_registry.check_handle(srv.hub, re.sub(r"[^a-zA-Z0-9_-]+", "", req.handle), slot_id)
        for field_name in ("name", "handle", "role", "specialty", "model", "effort", "sandbox", "accent", "reserved"):
            val = getattr(req, field_name)
            if val is not None:
                if field_name == "handle":
                    val = re.sub(r"[^a-zA-Z0-9_-]+", "", str(val).lstrip("@")).lower() or srv.HANDLE_DEFAULTS.get(
                        slot_id, f"unit{slot_id}"
                    )
                scfg[field_name] = val
        srv.save_config(srv.hub.config)
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True, "slot": scfg}

    @router.post("/api/slots/{slot_id}/login")
    async def api_slot_login(slot_id: int) -> dict[str, Any]:
        scfg = srv.hub.get_slot_cfg(slot_id)
        if scfg.get("provider") == "ollama":
            await srv.hub.refresh_auth(slot_id)
            return {"ok": True, "message": "UNIT-06 usa Ollama local (no requiere login de OpenAI)."}
        if scfg.get("provider") == "opencode":
            await srv.hub.refresh_auth(slot_id)
            return {"ok": True, "message": "UNIT-07 usa tu sesión local de OpenCode Go (~/.local/share/opencode)."}
        pdir = srv.profile_dir(slot_id)
        kitty = shutil.which("kitty")
        if not kitty:
            raise HTTPException(status_code=500, detail="kitty no encontrado; corre: eter-swarm login " + str(slot_id))
        cmd = (
            f'echo "=== Login .eter Swarm · {scfg["code"]} ===";'
            f'echo "CODEX_HOME={pdir}";'
            f'CODEX_HOME="{pdir}" "{srv.CODEX_BIN}" login;'
            f'echo ""; echo "Listo. Cierra esta ventana y pulsa Verificar cuentas."'
        )
        await asyncio.to_thread(
            subprocess.Popen, [kitty, "--title", f"Swarm Login · {scfg['code']}", "-e", "bash", "-c", cmd]
        )
        return {"ok": True, "message": f"Ventana de login abierta en Kitty para {scfg['code']}"}

    @router.post("/api/slots/{slot_id}/quality-gates")
    async def api_slot_quality_gates(slot_id: int) -> dict[str, Any]:
        rt = srv.hub.runtimes.get(slot_id)
        if not rt:
            raise HTTPException(status_code=404, detail="Slot no existe")
        proj = srv.hub.active_project()
        target = Path(rt.worktree_path if rt.project_id == proj["id"] and rt.worktree_path else proj["cwd"])
        cmds = list(srv.hub.config.get("quality_gates") or [])
        if not cmds:
            return {"ok": True, "results": [], "message": "Sin Quality Gates configurados"}
        loop = asyncio.get_running_loop()
        results = await loop.run_in_executor(None, srv.run_quality_gates, target, cmds)
        rt.quality_gates = results
        await srv.hub.broadcast({"type": "slot_update", "slot": rt.to_public()})
        return {"ok": all(r["ok"] for r in results), "results": results}

    @router.post("/api/slots/{slot_id}/summarize-diff")
    async def api_summarize_diff(slot_id: int) -> dict[str, Any]:
        rt = srv.hub.runtimes.get(slot_id)
        if not rt:
            raise HTTPException(status_code=404, detail="Slot no existe")
        proj = srv.hub.active_project()
        worktree = rt.worktree_path if rt.project_id == proj["id"] else None
        target = Path(worktree or proj["cwd"])
        if not target or not target.exists():
            return {"summary": "Sin workspace activo.", "commit_message": ""}
        info = await asyncio.to_thread(srv.git_ops.get_full_diff, target, rt.base_sha if worktree else None)
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, srv.ollama_ops.summarize_diff_and_commit, info.get("diff", ""))

    @router.post("/api/slots/{slot_id}/stop")
    async def api_stop_slot(slot_id: int) -> dict[str, Any]:
        return await srv.hub.stop_slot(slot_id)

    @router.post("/api/stop-all")
    async def api_stop_all() -> dict[str, Any]:
        await srv.minion_routines.stop_current(srv.hub)
        for pid in list(srv.hub.coordinator.flows):
            await srv.hub.coordinator.cancel(pid, origin="stop_all")
        return {"ok": True, "results": [await srv.hub.stop_slot(sid) for sid in list(srv.hub.runtimes.keys())]}

    @router.get("/api/slots/{slot_id}/diff")
    async def api_slot_diff(slot_id: int) -> dict[str, Any]:
        rt = srv.hub.runtimes.get(slot_id)
        if not rt:
            raise HTTPException(status_code=404, detail="Slot no existe")
        proj = srv.hub.active_project()
        worktree = rt.worktree_path if rt.project_id == proj["id"] else None
        target = Path(worktree or proj["cwd"])
        if not target or not target.exists():
            return {
                "status": "",
                "diff": "",
                "files": 0,
                "worktree": False,
                "apply_check": {"can_apply": True, "detail": ""},
            }
        info = await asyncio.to_thread(srv.git_ops.get_full_diff, target, rt.base_sha if worktree else None)
        info["worktree"] = bool(worktree)
        info["branch"] = rt.worktree_branch if worktree else None
        info["quality_gates"] = rt.quality_gates if rt.project_id == proj["id"] else []
        if info.get("preview_only"):
            info["apply_check"] = {"can_apply": False, "detail": "Vista previa con caracteres no UTF-8."}
        elif worktree and rt.repo_root and info.get("diff"):
            info["apply_check"] = srv.git_ops.check_apply_patch(Path(rt.repo_root), info["diff"])
        else:
            info["apply_check"] = {"can_apply": True, "detail": "Sin cambios"}
        return info

    @router.post("/api/slots/{slot_id}/worktree/apply")
    async def api_apply_worktree(slot_id: int, req: ApplyPatchReq | None = None) -> dict[str, Any]:
        rt = srv.hub.runtimes.get(slot_id)
        if rt and rt.worktree_path and rt.project_id != srv.hub.active_project()["id"]:
            raise HTTPException(409, "El worktree no pertenece al proyecto activo.")
        if not rt or not rt.worktree_path or not rt.repo_root:
            raise HTTPException(status_code=400, detail="Este slot no tiene un worktree activo")
        info = srv.git_ops.get_full_diff(Path(rt.worktree_path), rt.base_sha)
        if info.get("preview_only"):
            raise HTTPException(409, "No se puede aplicar una vista previa con caracteres no UTF-8.")
        try:
            return srv.git_ops.apply_patch(
                Path(rt.repo_root),
                info.get("diff", ""),
                commit_message=req.commit_message if req else None,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/api/slots/{slot_id}/worktree/cleanup")
    async def api_cleanup_worktree(slot_id: int) -> dict[str, Any]:
        rt = srv.hub.runtimes.get(slot_id)
        if rt and rt.worktree_path and rt.project_id != srv.hub.active_project()["id"]:
            raise HTTPException(409, "El worktree no pertenece al proyecto activo.")
        if not rt or not rt.worktree_path or not rt.repo_root:
            return {"ok": True, "message": "Sin worktree activo"}
        if rt.status == "running" or rt.process is not None or (rt.task and not rt.task.done()):
            raise HTTPException(status_code=409, detail="El worktree sigue en uso.")
        try:
            srv.git_ops.cleanup_worktree(Path(rt.repo_root), Path(rt.worktree_path), rt.worktree_branch)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        rt.worktree_path = None
        rt.worktree_branch = None
        rt.base_sha = None
        await srv.hub.broadcast({"type": "slot_update", "slot": rt.to_public()})
        return {"ok": True, "message": f"Worktree de Slot {slot_id} eliminado"}

    return router
