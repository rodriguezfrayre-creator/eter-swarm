"""State restore, broadcast, snapshot, memory, runners and stop_slot mixin for SwarmHub."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException

import agent_registry
import chat_access
import cognitive_ops
import db
import docs_ops
import git_ops
import hierarchy_provider
import odyssey_store
import ollama_ops
import opencode_ops
import slot_runners
import state
import studio_skills
import web_ops
from config import (
    ANTIGRAVITY_MCP_CONFIG,
    APP_DIR,
    CODEX_BIN,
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


class HubOpsMixin:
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

