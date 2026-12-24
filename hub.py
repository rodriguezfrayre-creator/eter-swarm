"""SwarmHub central orchestrator assembled from HubDispatchMixin and HubOpsMixin."""

from __future__ import annotations

import asyncio

from fastapi import WebSocket

import agent_registry
import arch_gate
import chat_access
import db
import hierarchy
import hierarchy_provider
import opencode_ops
import preview_ops
import state
import swarm_browser
from config import (
    CODEX_BIN,
    DEFAULT_SLOTS,
    is_recipe_worker_busy,
    load_config,
    profile_dir,
)
from hub_dispatch import HubDispatchMixin
from hub_ops import HubOpsMixin
from slot_catalog import (
    read_slot_models,
    read_slot_quota,
    supervisor_recommend,
)
from slot_runtime import (
    SlotRuntime,
)


class SwarmHub(HubDispatchMixin, HubOpsMixin):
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
        workspace_cwd = kwargs.get("cwd") or (self.active_project().get("cwd") if not kwargs.get("web_chat") else "")
        kwargs["system"] = arch_gate.inject_modularity_rules(kwargs.get("system", ""), workspace_cwd)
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

