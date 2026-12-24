"""FastAPI lifespan and periodic background tasks for .eter Swarm."""

from __future__ import annotations

import asyncio
import fcntl
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

import chat_access
import chat_recovery
import db
import hierarchy
import minion_routines
import odyssey_api
import opencode_ops
import state


async def clean_temporary_attachments():
    while True:
        try:
            await asyncio.to_thread(db.cleanup_attachments, time.time())
        except (sqlite3.Error, OSError, ValueError):
            hierarchy.log.exception("Could not clean expired attachments")
        await asyncio.sleep(300)


async def refresh_dashboard_quotas():
    # Ephemeral turns do not update the historic session files.
    while True:
        try:
            if state.resolve("hub", state.hub).clients or not state.resolve("fairy_ops", state.fairy_ops).last:
                await state.resolve("fairy_ops", state.fairy_ops).refresh()
                if (chat_access._last_status or {}).get("connected"):
                    await chat_access.claude_quota.refresh(chat_access._run)
                if state.resolve("hub", state.hub).clients:
                    await state.resolve("hub", state.hub).broadcast({"type": "state", "state": state.resolve("hub", state.hub).snapshot()})
        except Exception:  # noqa: BLE001 - preserve periodic refresh after a failed update
            hierarchy.log.warning("No se pudieron actualizar las cuotas.")
        await asyncio.sleep(120)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # A second local server must never mark a live server's jobs as interrupted.
    with db.DB_PATH.with_suffix(".server.lock").open("a") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db.recover_interrupted()
        chat_dir = Path.home() / ".config" / "eter-swarm"
        if db.DB_PATH == chat_dir / "swarm.db":
            backups = sorted(chat_dir.glob("respaldo-*/swarm.db"),
                             key=lambda path: path.stat().st_mtime, reverse=True)
            for backup in backups:
                try:
                    await asyncio.to_thread(chat_recovery.recover_backups, [backup])
                except (OSError, sqlite3.Error):
                    hierarchy.log.exception("No se pudo recuperar el respaldo %s", backup.parent.name)
        budget = float(state.resolve("hub", state.hub).config.get("opencode_go_monthly_usd") or 60.0)
        await asyncio.to_thread(opencode_ops.read_opencode_go_usage, monthly_budget_usd=budget)

        # Legacy autonomous queues cannot grant human approval.
        state.resolve("hub", state.hub).coordinator.recover()
        auth = asyncio.create_task(state.resolve("hub", state.hub).refresh_auth())
        quotas = asyncio.create_task(refresh_dashboard_quotas())
        cleanup = asyncio.create_task(clean_temporary_attachments())
        active_hub = state.resolve("hub", state.hub)
        reminders = asyncio.create_task(odyssey_api.clock(active_hub))
        routines = asyncio.create_task(minion_routines.clock(active_hub))
        try:
            yield
        finally:
            await state.resolve("hub", state.hub).close_remote()
            auth.cancel()
            cleanup.cancel()
            quotas.cancel()
            reminders.cancel()
            routines.cancel()
            await asyncio.gather(auth, cleanup, quotas, reminders, routines, return_exceptions=True)
            try:
                await state.resolve("hub", state.hub).coordinator.shutdown()
            finally:
                state.resolve("hub", state.hub).previews.stop_all()


