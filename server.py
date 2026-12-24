#!/usr/bin/env python3
""".eter Swarm — Studio entrypoint: FastAPI app, middleware, router wiring and compatibility re-exports."""

from __future__ import annotations

import asyncio  # noqa: F401
import shutil  # noqa: F401
import subprocess  # noqa: F401
import sys
import time  # noqa: F401
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocketDisconnect  # noqa: F401
from fastapi.staticfiles import StaticFiles

import agent_registry
import chat_access
import cognitive_ops  # noqa: F401
import db  # noqa: F401
import docs_ops  # noqa: F401
import fairy_control
import fairy_expression  # noqa: F401
import fairy_rounds
import git_ops  # noqa: F401
import minion_routines  # noqa: F401
import mobile_approval
import odyssey_api
import ollama_ops  # noqa: F401
import opencode_ops  # noqa: F401
import pdf_ops  # noqa: F401
import remote_service
import routers
import slot_runners
import state
import studio_skills
import web_ops  # noqa: F401
from config import (  # noqa: F401
    ANTIGRAVITY_MCP_CONFIG,
    APP_DIR,
    ATTACHMENT_COOKIE,
    CODEX_BIN,
    CONFIG_FILE,
    CONFIG_ROOT,
    DEFAULT_BRANDING,
    DEFAULT_SLOTS,
    ETER_THEME_FILE,
    GLOBAL_CODEX_MODELS,
    HANDLE_DEFAULTS,
    IDLE_TIMEOUT,
    LIBRARY_DIR,
    MENTION_RE,
    NOTIFY_BIN,
    PROFILES_DIR,
    RECIPE_WORKER_LOCK,
    RUNS_DIR,
    SPECIALTY_DEFAULTS,
    STATIC_DIR,
    UPLOADS_DIR,
    VALID_EFFORTS,
    ensure_dirs,
    is_recipe_worker_busy,
    load_config,
    profile_dir,
    read_eter_theme,
    save_config,
)
from hub import SwarmHub
from lifecycle import (  # noqa: F401
    clean_temporary_attachments,
    lifespan,
    refresh_dashboard_quotas,
)
from models import ChatReq  # noqa: F401
from routers.chat import attachment_owner, parse_chat_mentions  # noqa: F401
from slot_catalog import (  # noqa: F401
    _apply_quota_resets,
    _codex_model_entries,
    _recent_quota_lines,
    is_quota_error,
    read_slot_models,
    read_slot_quota,
    supervisor_recommend,
    unit_access,
)
from slot_runtime import (  # noqa: F401
    SlotRuntime,
    _finish_run,
    _managed_run,
    _readline_unlimited,
    _terminate_process,
    check_slot_auth,
    codex_command,
    parse_qa_verdict,
    run_quality_gates,
    send_desktop_notify,
)

_QUOTA_CACHE = state.QUOTA_CACHE
_QUOTA_SCANS = state.QUOTA_SCANS
parse_codex_jsonl = slot_runners.parse_codex_jsonl

hub = SwarmHub()
fairy_ops = fairy_control.Control(hub, CONFIG_ROOT, CODEX_BIN, profile_dir, read_slot_quota, is_recipe_worker_busy)
rounds = fairy_rounds.Rounds(fairy_ops, Path.home() / "proyectos/fairy-mando")
state.register_singletons(hub, fairy_ops, rounds)

app = FastAPI(title=".eter Swarm · IA Leader", lifespan=lifespan)


@app.middleware("http")
async def _no_stale_static_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/assets/"):
        # Large local fonts and backgrounds have Starlette ETags for revalidation.
        response.headers["Cache-Control"] = "private, max-age=3600"
    elif request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

agent_registry.register(app, hub, save_config, CONFIG_ROOT, profile_dir, CODEX_BIN, check_slot_auth, is_recipe_worker_busy)
odyssey_api.register(app, hub)
remote_service.register(app, hub, save_config, attachment_owner)
mobile_approval.register(app, attachment_owner)
chat_access.register(app, attachment_owner)
studio_skills.register(app, hub, attachment_owner)
routers.mount_all(app, sys.modules[__name__])

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server:app", host="127.0.0.1", port=7700, reload=False)
