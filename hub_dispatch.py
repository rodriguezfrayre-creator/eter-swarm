"""Failover, specialist consultation and slot dispatch mixin for SwarmHub."""

from __future__ import annotations

import asyncio
import time
import uuid
from io import StringIO
from pathlib import Path
from typing import Any

from fastapi import HTTPException

import arch_gate
import chat_access
import db
import docs_ops
import git_ops
import odyssey_store
import ollama_ops
import state
from config import (
    is_recipe_worker_busy,
)
from slot_catalog import (
    read_slot_models,
    read_slot_quota,
    supervisor_recommend,
)


class HubDispatchMixin:
    def find_failover_slot(self, failed_slot_id: int, *, sandbox: str = "workspace-write") -> int | None:
        """Pick an available non-reserved, non-cooldown, logged-in fallback slot (cloud first, then UNIT-06 local)."""
        candidates = []
        recipe_busy = state.resolve("is_recipe_worker_busy", is_recipe_worker_busy)()
        for s in self.config["slots"]:
            if recipe_busy and s.get("provider") in ("opencode", "ollama"):
                continue
            sid = int(s["id"])
            if sid == failed_slot_id:
                continue
            if s.get("reserved"):
                continue
            # The local tool runner does not implement the read-only sandbox.
            if sandbox == "read-only" and s.get("provider") == "ollama":
                continue
            rt = self.runtimes[sid]
            if rt.status == "running" or rt.process is not None or rt.in_cooldown():
                continue
            if not rt.auth.get("logged_in"):
                continue
            quota = state.resolve("read_slot_quota", read_slot_quota)(s, float(self.config.get("opencode_go_monthly_usd") or 60.0))
            if quota.get("available") and any(
                quota.get(window, 100) <= 0 for window in ("primary_free", "secondary_free", "monthly_free")
            ):
                continue
            prio = 1 if s.get("provider") == "ollama" else 0
            candidates.append((prio, sid))
        candidates.sort()
        return candidates[0][1] if candidates else None

    async def consult_specialist(self, unit: str, question: str, cwd: str, project_id: str) -> str:
        """Run a separate, read-only consultation in the originating Fairy project."""
        try:
            sid = ollama_ops.resolve_specialist_unit(unit, self.config["slots"])
            rt = self.runtimes.get(sid)
            if rt is None:
                return "Error: especialista no configurado."
            if rt.status == "running":
                return "Error: especialista ocupado; consulta a otra unidad."
            if sid == 7 and state.resolve("is_recipe_worker_busy", is_recipe_worker_busy)():
                return "Error: OpenCode está ocupado con recetas."
            if self.get_slot_cfg(sid).get("provider") == "ollama":
                return "Error: recursión a Fairy bloqueada."
            if not question.strip():
                return "Error: question no puede estar vacía."
            if self is state.resolve("hub", state.hub):
                fops = state.resolve("fairy_ops", state.fairy_ops)
                await fops.refresh()
                fops.choose([sid], "read", question)
            await self.dispatch_slot(
                slot_id=sid,
                prompt=("Fairy solicita tu asesoría técnica de solo lectura. No modifiques archivos ni ejecutes "
                        "comandos que escriban. Devuelve hallazgos y recomendaciones para que Fairy los analice "
                        "y responda a Eter con su propia voz.\n\n" + question),
                cwd=cwd, sandbox="read-only", use_worktree=False, resume=False,
                allow_failover=False, project_id=project_id,
            )
            done = rt.done_event
            if done is None:
                return "Error: especialista sin evento de finalización."
            await asyncio.wait_for(done.wait(), timeout=90)
            return (rt.last_message or f"Sin respuesta del especialista (estado: {rt.status}).")[:2500]
        except TimeoutError:
            return "Error: el especialista no respondió en 90 segundos."
        except (ValueError, HTTPException) as exc:
            return f"Error al consultar especialista: {getattr(exc, 'detail', str(exc))}"

    async def dispatch_slot(
        self,
        slot_id: int,
        prompt: str,
        cwd: str,
        use_worktree: bool = False,
        reuse_existing_worktree: bool = False,
        resume: bool = False,
        images: list[str] | None = None,
        model: str | None = None,
        effort: str | None = None,
        sandbox: str | None = None,
        auto_route: bool = True,
        allow_failover: bool = True,
        mission_id: str | None = None,
        kanban_id: str | None = None,
        web_mode: str = "auto",
        auto_learn: bool = True,
        cognitive_mode: str = "auto",
        raw_user_query: str = "",
        project_id: str | None = None,
    ) -> dict[str, Any]:
        scfg = self.get_slot_cfg(slot_id)
        rt = self.runtimes[slot_id]

        if (
            state.resolve("is_recipe_worker_busy", is_recipe_worker_busy)()
            and scfg.get("provider") in ("opencode", "ollama")
            and "whatsapp-recetas" not in str(cwd)
            and self.active_project().get("id") != "whatsapp-recetas"
        ):
            raise HTTPException(
                status_code=409,
                detail="Unidad dedicada a procesar/imprimir recetas en curso; espera a que quede libre.",
            )

        # VRAM guard for UNIT-06 Fairy Local when gaming mode is active
        if scfg.get("provider") == "ollama" and ollama_ops.is_game_mode_active():
            ollama_ops.unload_loaded_models()
            raise HTTPException(
                status_code=409,
                detail="Modo Juego activo: Fairy Local (RTX 3050) liberó la VRAM para tu juego.",
            )

        if rt.process is not None and rt.process.returncode is not None and rt.task is None:
            rt.process = None
        if rt.status == "running" or rt.process is not None or (rt.task and not rt.task.done()):
            raise HTTPException(status_code=409, detail=f"Slot {slot_id} ya está ejecutando una tarea")

        img_list = [str(Path(p).expanduser().resolve()) for p in (images or []) if p and Path(p).expanduser().exists()]
        avail = state.resolve("read_slot_models", read_slot_models)(scfg)
        rec = state.resolve("supervisor_recommend", supervisor_recommend)(scfg, avail, prompt_hint=prompt, has_images=bool(img_list))

        explicit_model = (model if model is not None else scfg.get("model", "")).strip()
        if explicit_model:
            chosen_model = explicit_model
            chosen_effort = (effort or scfg.get("effort") or rec["effort"]).strip()
            routing_reason = "Configuración fija de unidad"
        elif auto_route:
            chosen_model = rec["model"]
            chosen_effort = (effort or rec["effort"]).strip()
            routing_reason = f"Supervisor Auto: {rec['reason']}"
        else:
            chosen_model = avail[0]["slug"]
            chosen_effort = (effort or scfg.get("effort") or "medium").strip()
            routing_reason = "Modelo por defecto de la cuenta"

        chosen_sandbox = (sandbox or scfg.get("sandbox") or "workspace-write").strip()
        run_id = uuid.uuid4().hex[:10]

        proj = db.get_project(project_id) if project_id is not None else self.active_project()
        if proj is None:
            raise HTTPException(status_code=404, detail="Proyecto no existe")
        pid = proj["id"]

        if reuse_existing_worktree and rt.project_id == pid and rt.worktree_path and Path(rt.worktree_path).exists():
            eff_cwd = Path(rt.worktree_path)
            wt_path: Path | None = eff_cwd
            wt_branch = rt.worktree_branch
            base_sha = rt.base_sha
            repo = Path(rt.repo_root) if rt.repo_root else git_ops.git_repo_root(str(eff_cwd))
        else:
            work_dir = Path(cwd).expanduser().resolve()
            if not work_dir.exists() or not work_dir.is_dir():
                raise HTTPException(status_code=400, detail=f"Directorio inválido: {cwd}")
            eff_cwd = work_dir
            wt_path = None
            wt_branch = None
            base_sha = None
            repo = git_ops.git_repo_root(str(work_dir))
            if use_worktree and repo is not None:
                try:
                    wt_path, wt_branch, base_sha = git_ops.create_worktree(repo, slot_id, run_id)
                except RuntimeError as exc:
                    raise HTTPException(status_code=409, detail=str(exc)) from exc
                eff_cwd = wt_path

        resume_tid = self.project_threads.get((pid, slot_id)) if (resume and scfg.get("provider") != "ollama") else None

        effective_prompt = prompt
        if (proj.get("inject_context") and len((raw_user_query or prompt).strip()) > 45 and not resume_tid
                and not (mission_id or "").startswith("fairy-")):
            ctx = docs_ops.build_injected_context(proj["id"], proj["name"])
            effective_prompt = f"{ctx}\n\n---\n[TAREA ASIGNADA]\n{prompt}"

        if scfg.get("provider") in ("codex", "opencode"):
            effective_prompt = chat_access.swarm_context(scfg) + "\n\n" + effective_prompt
        if not resume_tid:
            effective_prompt = arch_gate.inject_modularity_rules(effective_prompt, eff_cwd)

        if kanban_id:
            db.update_kanban_fields(kanban_id, column_name="running", run_id=run_id, slot_id=slot_id)

        if not resume_tid:
            self.project_threads.pop((pid, slot_id), None)
        rt.project_id = pid
        rt.chat_thread_id = odyssey_store.active(pid)
        rt.thread_id = resume_tid
        rt.thread_invalidated = False

        rt.status = "running"
        rt.run_id = run_id
        rt.mission_id = mission_id
        rt.kanban_id = kanban_id
        rt.prompt = prompt
        rt.cwd = str(eff_cwd)
        rt.active_model = chosen_model
        rt.active_effort = chosen_effort
        rt.routing_reason = routing_reason + (" · Continuando hilo" if resume_tid else "")
        rt.usage = {"input_tokens": 0, "output_tokens": 0}
        rt.worktree_path = str(wt_path) if wt_path else None
        rt.worktree_branch = wt_branch
        rt.base_sha = base_sha
        rt.repo_root = str(repo) if repo else None
        rt.quality_gates = []
        rt.failover_to = None
        rt.started_at = time.time()
        rt.finished_at = None
        rt.exit_code = None
        rt.last_message = ""
        rt.web_sources = []
        rt.learned_entry_id = ""
        rt.cognitive_mode = ""
        rt.done_event = asyncio.Event()
        rt.events.clear()
        rt._stream_prefix = StringIO()
        rt.record_event(
            {
                "ts": time.time(),
                "kind": "system",
                "text": (
                    f"{'Continuando hilo' if resume_tid else 'Iniciando'} {scfg['code']} · {chosen_model} ({chosen_effort})"
                    + (" [Ollama RTX 3050 · $0]" if scfg.get("provider") == "ollama" else "")
                    + (f" · {len(img_list)} img" if img_list else "")
                    + (f" [worktree {wt_branch}]" if wt_branch else "")
                ),
            }
        )

        if scfg.get("provider") == "ollama":
            rt.task = asyncio.create_task(
                self._run_ollama(
                    rt,
                    scfg,
                    effective_prompt,
                    eff_cwd,
                    chosen_model,
                    proj["id"],
                    effort=chosen_effort,
                    web_mode=web_mode,
                    auto_learn=auto_learn,
                    cognitive_mode=cognitive_mode,
                    raw_user_query=raw_user_query or prompt,
                    images=img_list,
                )
            )
        elif scfg.get("provider") == "opencode":
            rt.task = asyncio.create_task(
                self._run_opencode(
                    rt,
                    scfg,
                    effective_prompt,
                    eff_cwd,
                    chosen_model,
                    img_list,
                    resume_tid,
                    proj["id"],
                    chosen_sandbox,
                )
            )
        else:
            rt.task = asyncio.create_task(
                self._run_codex(
                    rt, scfg, effective_prompt, eff_cwd, chosen_model, chosen_effort, chosen_sandbox, img_list, resume_tid, allow_failover, proj["id"]
                )
            )
        await self.broadcast({"type": "slot_update", "slot": rt.to_public()})
        return {
            "run_id": run_id,
            "slot_id": slot_id,
            "model": chosen_model,
            "effort": chosen_effort,
            "resumed": bool(resume_tid),
            "routing_reason": rt.routing_reason,
            "cwd": str(eff_cwd),
            "worktree_branch": wt_branch,
        }

