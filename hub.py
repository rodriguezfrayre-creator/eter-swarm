"""SwarmHub central orchestrator extracted verbatim from server.py."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from io import StringIO
from pathlib import Path
from typing import Any

from fastapi import HTTPException, WebSocket

import agent_registry
import chat_access
import cognitive_ops
import db
import docs_ops
import git_ops
import hierarchy
import hierarchy_provider
import odyssey_store
import ollama_ops
import opencode_ops
import preview_ops
import slot_runners
import state
import studio_skills
import swarm_browser
import web_ops
from config import (
    ANTIGRAVITY_MCP_CONFIG,
    APP_DIR,
    CODEX_BIN,
    DEFAULT_SLOTS,
    is_recipe_worker_busy,
    load_config,
    profile_dir,
    read_eter_theme,
    save_config,
)
from slot_catalog import (
    read_slot_models,
    read_slot_quota,
    supervisor_recommend,
    unit_access,
)
from slot_runtime import (
    SlotRuntime,
    _finish_run,
    _managed_run,
    _terminate_process,
    check_slot_auth,
)


class SwarmHub:
    def __init__(self) -> None:
        self.config = state.resolve("load_config", load_config)()
        self.runtimes: dict[int, SlotRuntime] = {
            s["id"]: SlotRuntime(slot_id=s["id"]) for s in self.config["slots"]
        }
        self.project_threads: dict[tuple[str, int], str] = db.get_project_threads()
        self._restore_from_db()
        self.coordinator = hierarchy.Coordinator(self, self.hierarchy_roster, self.hierarchy_turn)
        self.previews = preview_ops.PreviewManager()
        self.clients: dict[WebSocket, asyncio.Queue[str]] = {}
        self._usage_refresh: asyncio.Task | None = None
        self.supervisor_event = asyncio.Event()
        self.supervisor_listeners: int = 0
        self.supervisor_typing_projects: set[str] = set()

    async def close_remote(self):
        """Overridden by the SSH controller on the serving hub."""

    async def hierarchy_roster(self):
        await state.resolve("fairy_ops", state.fairy_ops).refresh()
        available = {}
        for slot in self.config["slots"]:
            sid = slot["id"]
            if slot["provider"] not in ("codex", "opencode") or slot.get("reserved"):
                continue
            if slot["provider"] == "opencode" and state.resolve("is_recipe_worker_busy", is_recipe_worker_busy)():
                continue
            rt = self.runtimes[sid]
            quota = state.resolve("read_slot_quota", read_slot_quota)(slot, float(self.config.get("opencode_go_monthly_usd") or 60))
            if (not rt.auth.get("logged_in") or rt.status == "running" or rt.in_cooldown()
                    or not quota.get("available") or (quota.get("primary_free") or 0) <= 30
                    or (quota.get("secondary_free") or 0) <= 50 or quota.get("monthly_free", 100) <= 30):
                continue
            mode = " · solo lectura" if slot.get("sandbox") != "workspace-write" else ""
            if slot["provider"] == "opencode":
                mode += (" · terminal con escritura" if hierarchy_provider.oc_terminal_available() and not mode else " · archivos sin terminal")
            available[sid] = f'{slot["code"]} · {slot["name"][:50]} · {slot["role"][:130]}{mode}'
        return available

    def model_options(self, sid):
        return state.resolve("read_slot_models", read_slot_models)(self.get_slot_cfg(sid))

    async def hierarchy_turn(self, sid, **kwargs):
        if sid >= 9:
            return await agent_registry.turn(self, sid, **kwargs)
        slot = chat_access.claude_identity(self) if sid == chat_access.CLAUDE else self.get_slot_cfg(sid)
        kwargs["system"] = kwargs.get("system", "") + chat_access.swarm_context(slot, web=kwargs.get("web_chat", False))
        if sid == chat_access.CLAUDE:
            return await chat_access.claude_turn(**kwargs)
        record = kwargs.pop("route_record",None)
        audit = kwargs.get("audit")
        if audit is not None:
            # Resolve the approved role ID from the built-in catalog only. Custom names can contain PII.
            for default in DEFAULT_SLOTS:
                if audit.role == default["code"] and slot.get("role") == default["role"]:
                    audit.role = default["role"]
                    break
        options = kwargs.pop("leader_options", None)
        if options:
            slot = dict(slot, **options)
            if slot["provider"] == "opencode":
                slot["_variant"] = options["effort"]
        if sid not in await self.hierarchy_roster():
            raise RuntimeError(f'{slot["code"]} no tiene sesión, disponibilidad o cuota suficiente.')
        if slot["provider"] == "opencode":
            if kwargs.get("mission_files"):
                raise RuntimeError("OpenCode no tiene acceso a adjuntos privados. Asigna esta tarea a Codex.")
            if record is not None:
                record.update(agent_id=sid,model=opencode_ops.go_model(slot),
                              effort=slot.get("_variant") or "",reason="Perfil de OpenCode Go")
            if kwargs.get("web_chat"):
                return await swarm_browser.opencode_chat(hierarchy_provider.invoke, slot=slot, **kwargs)
            return await hierarchy_provider.invoke(slot=slot, **kwargs)
        # Match the automatic profile shown by the UI instead of using a CLI default
        # that may point to an overloaded model. Explicit choices are unchanged.
        automatic = not slot.get("model")
        if automatic:
            models = state.resolve("read_slot_models", read_slot_models)(slot)
            choice = state.resolve("supervisor_recommend", supervisor_recommend)(slot, models, has_images=bool(kwargs.get("images") or kwargs.get("planning_images")))
            if models and all("efforts" in m for m in models):
                import mission_routing
                choice = mission_routing.choose(slot,models,choice,system=kwargs.get("system",""),
                    payload=kwargs.get("payload",""),worker=bool(kwargs.get("worker")),
                    images=bool(kwargs.get("images") or kwargs.get("planning_images")),
                    quota=state.resolve("read_slot_quota", read_slot_quota)(slot))
                if kwargs.get("worker") and choice.get("model") and not slot.get("reserved"):
                    import mission_insights
                    import mission_strategy
                    import usage_meter
                    pid=usage_meter.trace().get("project_id")
                    kind=mission_strategy.category(mission_routing._read(kwargs.get("payload","")).get("instruction",""))
                    records=await asyncio.to_thread(mission_insights.advice,pid,kind)
                    choice=mission_insights.pick_model(choice,records["ranked"],sid,models,state.resolve("read_slot_quota", read_slot_quota)(slot),
                        bool(kwargs.get("images") or kwargs.get("planning_images")))
                if not choice.get("model"):
                    raise RuntimeError("No hay modelo automático compatible. Elige un modelo.")
            if any(m.get("slug")==choice.get("model") for m in models):
                slot = dict(slot,model=choice["model"],effort=choice.get("effort") or slot.get("effort"))
        if record is not None:
            record.update(agent_id=sid,model=slot.get("model") or "Auto",effort=slot.get("effort") or "",
                          reason=choice.get("reason","Perfil automático") if automatic else "Perfil manual")
        session = dict(slot, _bin=state.resolve("CODEX_BIN", CODEX_BIN), _profile=str(state.resolve("profile_dir", profile_dir)(sid)))
        try:
            return await hierarchy_provider.invoke(slot=session, **kwargs)
        except hierarchy_provider.CapacityBeforeStart as exc:
            if kwargs.get("worker") and not automatic:
                raise
            if not automatic or self.get_slot_cfg(sid).get("model"):
                raise RuntimeError(str(exc)) from None
            visual = bool(kwargs.get("images") or kwargs.get("planning_images"))
            choices = ("gpt-6.1-terra", "gpt-6-luna") if visual else ("gpt-6-luna", "gpt-6.1-sol")
            by_slug = {m["slug"]: m for m in models}
            alternate = next((m for m in choices if m != slot.get("model") and m in by_slug), None)
            if not alternate or sid not in await self.hierarchy_roster():
                if kwargs.get("worker"):raise
                raise RuntimeError(str(exc)) from None
            # Same account, workspace, permissions and approved task. Never
            # retry timed-out or partially executed commands.
            effort = by_slug[alternate].get("default_effort") or "low"
            if record is not None:
                record.update(model=alternate,effort=effort,reason="Relevo por saturación antes de iniciar")
            hierarchy.log.info("Unidad %s saturada al iniciar. Modelo de respaldo %s", sid, alternate)
            try:
                return await hierarchy_provider.invoke(
                    slot=dict(session, model=alternate, effort=effort), **kwargs)
            except hierarchy_provider.CapacityBeforeStart:
                if kwargs.get("worker"):raise
                raise RuntimeError("Los dos modelos están saturados. No se inició la tarea.") from None

    def _restore_from_db(self) -> None:
        latest = db.get_latest_runs_by_slot()
        for sid, row in latest.items():
            rt = self.runtimes.get(sid)
            if not rt:
                continue
            rt.run_id = row.get("run_id")
            rt.thread_id = row.get("thread_id")
            rt.project_id = row.get("project_id")
            rt.active_model = row.get("model") or ""
            rt.active_effort = row.get("effort") or ""
            rt.routing_reason = row.get("routing_reason") or ""
            rt.cwd = row.get("cwd") or ""
            rt.last_message = row.get("last_message") or ""
            rt.exit_code = row.get("exit_code")
            rt.base_sha = row.get("base_sha")
            try:
                rt.quality_gates = json.loads(row.get("quality_gates_json") or "[]")
            except ValueError:
                rt.quality_gates = []
            rt.usage = {
                "input_tokens": int(row.get("input_tokens") or 0),
                "output_tokens": int(row.get("output_tokens") or 0),
            }
            wt = row.get("worktree_path")
            if wt and Path(wt).exists():
                rt.worktree_path = wt
                rt.worktree_branch = row.get("worktree_branch")
                repo = git_ops.primary_worktree(Path(wt))
                rt.repo_root = str(repo) if repo else None
            rt.status = row.get("status") if row.get("status") in ("done", "error", "stopped") else "idle"

    async def broadcast(self, payload: dict[str, Any]) -> None:
        if not self.clients:
            return
        msg = json.dumps(payload, ensure_ascii=False)
        for ws, queue in list(self.clients.items()):
            try:
                queue.put_nowait(msg)
            except asyncio.QueueFull:
                # The writer closes with 1013 so the client resyncs from a fresh state.
                self.clients.pop(ws, None)
        # CLI pipes can already have many complete lines ready to read.
        await asyncio.sleep(0)

    def get_slot_cfg(self, slot_id: int) -> dict[str, Any]:
        for s in self.config["slots"]:
            if s["id"] == slot_id:
                return s
        raise HTTPException(status_code=404, detail=f"Slot {slot_id} no existe")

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

    async def refresh_auth(self, slot_id: int | None = None) -> None:
        ids = [slot_id] if slot_id else list(self.runtimes.keys())
        loop = asyncio.get_running_loop()
        for sid in ids:
            scfg = self.get_slot_cfg(sid)
            self.runtimes[sid].auth = await loop.run_in_executor(None, check_slot_auth, scfg)
        await self.broadcast({"type": "state", "state": self.snapshot()})

    def active_project(self) -> dict[str, Any]:
        pid = self.config.get("active_project_id") or db.DEFAULT_PROJECT_ID
        proj = db.get_project(pid)
        if proj:
            return proj
        projs = db.list_projects()
        if projs:
            self.config["active_project_id"] = projs[0]["id"]
            state.resolve("save_config", save_config)(self.config)
            return projs[0]
        return db.upsert_project(
            {"id": db.DEFAULT_PROJECT_ID, "name": ".eter Swarm", "cwd": str(APP_DIR), "quality_gates": [], "inject_context": True}
        )

    async def _refresh_usage(self, budget: float, previous: dict[str, Any]) -> None:
        latest = await asyncio.to_thread(opencode_ops.read_opencode_go_usage, monthly_budget_usd=budget)
        if self.clients and latest != previous:
            await self.broadcast({"type": "state", "state": self.snapshot()})

    def snapshot(self) -> dict[str, Any]:
        budget = float(self.config.get("opencode_go_monthly_usd") or 60.0)
        usage, stale = opencode_ops.cached_usage(budget)
        if stale and usage is not None:
            # Only dashboard estimates may lag. Routing checks the current data.
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                usage = None
            else:
                if self._usage_refresh is None or self._usage_refresh.done():
                    self._usage_refresh = loop.create_task(self._refresh_usage(budget, usage))
        if usage is None:
            usage = opencode_ops.read_opencode_go_usage(monthly_budget_usd=budget)
        return self._snapshot(budget, usage)

    @db.connection_scope()
    def _snapshot(self, oc_budget: float, oc_usage: dict[str, Any]) -> dict[str, Any]:
        proj = self.active_project()
        pid = proj["id"]
        totals = db.get_slot_totals()
        slots_out = []
        for s in self.config["slots"]:
            avail = state.resolve("read_slot_models", read_slot_models)(s)
            rec = state.resolve("supervisor_recommend", supervisor_recommend)(s, avail)
            slots_out.append(
                {
                    **s,
                    "available_models": avail,
                    "recommended": rec,
                    "quota": state.resolve("read_slot_quota", read_slot_quota)(s, dashboard=True, opencode_usage=oc_usage),
                    "totals": totals.get(s["id"], {"runs": 0, "input_tokens": 0, "output_tokens": 0}),
                    "runtime": self.runtimes[s["id"]].to_public(),
                    "access": unit_access(s),
                }
            )
        inbox = db.list_supervisor_inbox(20, project_id=pid)
        mcp_registered = False
        if state.resolve("ANTIGRAVITY_MCP_CONFIG", ANTIGRAVITY_MCP_CONFIG).exists():
            try:
                mcp_registered = "eter-swarm" in state.resolve("ANTIGRAVITY_MCP_CONFIG", ANTIGRAVITY_MCP_CONFIG).read_text(encoding="utf-8")
            except OSError:
                pass
        gemini_key = bool(os.environ.get("GEMINI_API_KEY") or self.config.get("gemini_api_key"))
        # Never expose raw API key to frontend snapshot
        safe_cfg = {k: v for k, v in self.config.items() if k != "gemini_api_key"}
        active_thread = odyssey_store.active(pid)
        messages = db.list_chat_messages(pid, 81, preview=True, thread_id=active_thread)
        return {
            "config": safe_cfg,
            "active_project": proj,
            "thread_id": active_thread,
            "thread_title": odyssey_store.active_title(pid),
            "active_skills": studio_skills.active(pid),
            "general_chat": chat_access.snapshot(self.coordinator),
            "thread_recovered": odyssey_store.is_recovered(pid, active_thread),
            "orchestration": self.coordinator.view(pid),
            "projects": db.list_projects(),
            "docs": docs_ops.read_all_docs(pid),
            "slots": slots_out,
            # Squad-only units outside config["slots"]; never routed through slot endpoints.
            "external_units": [chat_access.squad_unit(
                totals, SlotRuntime(slot_id=chat_access.CLAUDE).to_public(),
                hierarchy_provider.oc_terminal_available(), self), *agent_registry.units(self)],
            "recent_runs": db.get_recent_runs(25, project_id=pid, preview=True),
            "kanban": db.list_kanban(project_id=pid),
            "fairy_rounds": None,
            "pipelines": db.list_pipelines(15, project_id=pid),
            "chat_messages": messages[-80:],
            "chat_has_more": len(messages) > 80,
            "knowledge": db.list_knowledge_entries(40),
            "library_docs": db.list_library_docs(),
            "opencode_usage": oc_usage,
            "supervisor_inbox": inbox,
            "antigravity_bridge": {
                "mcp_registered": mcp_registered,
                "gemini_api_configured": gemini_key,
                "listener_active": self.supervisor_listeners > 0,
                "supervisor_typing": pid in self.supervisor_typing_projects,
                "pending_count": sum(1 for x in inbox if x.get("status") == "pending"),
            },
            "previews": self.previews.status_all(),
            "game_mode": ollama_ops.is_game_mode_active(),
            "codex_bin": state.resolve("CODEX_BIN", CODEX_BIN),
            "eter_theme": state.resolve("read_eter_theme", read_eter_theme)(),
        }

    def remember_thread(self, rt: SlotRuntime, thread_id: str) -> None:
        if rt.project_id is not None and not rt.thread_invalidated:
            rt.thread_id = thread_id
            self.project_threads[(rt.project_id, rt.slot_id)] = thread_id

    def clear_project_chat(self, project_id: str) -> None:
        db.clear_chat_messages(project_id)
        for key in list(self.project_threads):
            if key[0] == project_id:
                del self.project_threads[key]
        for rt in self.runtimes.values():
            if rt.project_id == project_id:
                rt.thread_id = None
                rt.thread_invalidated = True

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

    def save_consolidated_knowledge(
        self,
        topic: str,
        summary: str,
        sources: list[dict[str, str]] | None = None,
        tags: str = "web,fairy",
        origin: str = "auto-web",
    ) -> dict[str, Any]:
        """A-MEM / Mem0 consolidation: merge into existing similar topic + compute Zettelkasten links."""
        existing_all = db.list_knowledge_entries(80)
        match = cognitive_ops.find_similar_knowledge_entry(existing_all, topic)
        if match:
            entry_id = match["id"]
            revs = int(match.get("revisions") or 1) + 1
            merged_sources = cognitive_ops.merge_sources(match.get("sources") or [], sources or [])
            merged_tags = ",".join(sorted({t.strip() for t in f"{match.get('tags', '')},{tags}".split(",") if t.strip()}))
        else:
            entry_id = uuid.uuid4().hex[:10]
            revs = 1
            merged_sources = (sources or [])[:6]
            merged_tags = tags

        links = cognitive_ops.compute_knowledge_links(existing_all, topic, summary, exclude_id=entry_id, limit=3)
        entry = db.upsert_knowledge_entry(
            {
                "id": entry_id,
                "topic": topic[:130].strip(),
                "summary": summary[:1500].strip(),
                "sources": merged_sources,
                "tags": merged_tags,
                "origin": origin,
                "revisions": revs,
                "links": links,
            }
        )
        web_ops.sync_knowledge_markdown(db.list_knowledge_entries(80), docs_ops.KNOWLEDGE_FILE)
        return entry

    @_managed_run
    async def _run_ollama(
        self, rt: SlotRuntime, scfg: dict[str, Any], prompt: str, eff_cwd: Path, model: str,
        project_id: str, effort: str = "medium", web_mode: str = "auto", auto_learn: bool = True,
        cognitive_mode: str = "auto", raw_user_query: str = "", images: list[str] | None = None,
    ) -> None:
        await slot_runners.run_ollama(
            sys.modules.get("server") or sys.modules[__name__], self, rt, scfg, prompt, eff_cwd, model, project_id,
            effort=effort, web_mode=web_mode, auto_learn=auto_learn, cognitive_mode=cognitive_mode,
            raw_user_query=raw_user_query, images=images,
        )

    @_managed_run
    async def _run_opencode(
        self, rt: SlotRuntime, scfg: dict[str, Any], prompt: str, eff_cwd: Path, model: str,
        images: list[str], resume_tid: str | None, project_id: str = db.DEFAULT_PROJECT_ID,
        sandbox: str = "workspace-write",
    ) -> None:
        await slot_runners.run_opencode(
            sys.modules.get("server") or sys.modules[__name__], self, rt, scfg, prompt, eff_cwd, model, images, resume_tid,
            project_id=project_id, sandbox=sandbox,
        )

    @_managed_run
    async def _run_codex(
        self, rt: SlotRuntime, scfg: dict[str, Any], prompt: str, eff_cwd: Path, model: str,
        effort: str, sandbox: str, images: list[str], resume_tid: str | None,
        allow_failover: bool, project_id: str = db.DEFAULT_PROJECT_ID,
    ) -> None:
        await slot_runners.run_codex(
            sys.modules.get("server") or sys.modules[__name__], self, rt, scfg, prompt, eff_cwd, model, effort, sandbox,
            images, resume_tid, allow_failover, project_id=project_id,
        )

    async def stop_slot(self, slot_id: int) -> dict[str, Any]:
        rt = self.runtimes.get(slot_id)
        if not rt:
            raise HTTPException(status_code=404, detail="Slot no existe")
        task, done = rt.task, rt.done_event
        if rt.process is not None and (task is None or task.done()):
            await _terminate_process(rt.process)
            if rt.process.returncode is not None:
                rt.process = None
        if rt.status == "running" or (task and not task.done() and done and not done.is_set()):
            rt.status = "stopped"
            rt.record_event({"ts": time.time(), "kind": "system", "text": "Detenido por el supervisor."})
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if done and not done.is_set() and rt.done_event is done:
                # A task cancelled before its first instruction has no finally block.
                await _terminate_process(rt.process)
                rt.exit_code = -1
                await _finish_run(self, rt, self.get_slot_cfg(slot_id), rt.project_id)
        return {"slot_id": slot_id, "status": rt.status}

