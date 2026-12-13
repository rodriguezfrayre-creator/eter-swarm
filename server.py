#!/usr/bin/env python3
"""
.eter Swarm v2 — Multi-Account Codex Supervisor Harness & Mission Control.
Features: 5 isolated CODEX_HOME slots, SQLite persistence, session resume,
image attachments (-i), Git Worktrees + diff feedback loop, Kanban board,
3-stage automatic pipeline (Plan -> Implement -> QA), and Hyprland notify-send.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import db

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
CONFIG_ROOT = Path.home() / ".config" / "eter-swarm"
PROFILES_DIR = CONFIG_ROOT / "profiles"
RUNS_DIR = CONFIG_ROOT / "runs"
UPLOADS_DIR = CONFIG_ROOT / "uploads"
CONFIG_FILE = CONFIG_ROOT / "config.json"
WORKTREES_DIR = Path("/tmp/eter-swarm-worktrees")
ETER_THEME_FILE = Path.home() / ".config" / "eter" / "theme.json"
GLOBAL_CODEX_MODELS = Path.home() / ".codex" / "models_cache.json"
CODEX_BIN = shutil.which("codex") or str(Path.home() / ".local" / "bin" / "codex")
NOTIFY_BIN = shutil.which("notify-send")

VALID_EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra", "persistent")

DEFAULT_SLOTS = [
    {
        "id": 1,
        "code": "UNIT-01",
        "name": "Astra Prime",
        "role": "Arquitecto & Planificación",
        "specialty": "architecture",
        "accent": "#ff5d8f",
        "model": "",
        "effort": "high",
        "sandbox": "workspace-write",
        "reserved": False,
    },
    {
        "id": 2,
        "code": "UNIT-02",
        "name": "Hoshimi UI",
        "role": "Frontend & Dirección Visual",
        "specialty": "visual",
        "accent": "#f5c451",
        "model": "",
        "effort": "medium",
        "sandbox": "workspace-write",
        "reserved": True,
    },
    {
        "id": 3,
        "code": "UNIT-03",
        "name": "Silver Core",
        "role": "Backend & Sistemas",
        "specialty": "coding",
        "accent": "#6ecbff",
        "model": "",
        "effort": "medium",
        "sandbox": "workspace-write",
        "reserved": False,
    },
    {
        "id": 4,
        "code": "UNIT-04",
        "name": "Stelle QA",
        "role": "Auditoría, Tests & Seguridad",
        "specialty": "audit",
        "accent": "#b58bff",
        "model": "",
        "effort": "high",
        "sandbox": "read-only",
        "reserved": False,
    },
    {
        "id": 5,
        "code": "UNIT-05",
        "name": "Bangboo Ops",
        "role": "Docs, Git & Automatización",
        "specialty": "ops",
        "accent": "#4de3a6",
        "model": "",
        "effort": "low",
        "sandbox": "workspace-write",
        "reserved": False,
    },
]

SPECIALTY_DEFAULTS = {1: "architecture", 2: "visual", 3: "coding", 4: "audit", 5: "ops"}


def ensure_dirs() -> None:
    for d in (CONFIG_ROOT, PROFILES_DIR, RUNS_DIR, UPLOADS_DIR, WORKTREES_DIR):
        d.mkdir(parents=True, exist_ok=True)
    for slot in DEFAULT_SLOTS:
        (PROFILES_DIR / f"slot-{slot['id']}").mkdir(parents=True, exist_ok=True)
    db.init_db()


def load_config() -> dict[str, Any]:
    ensure_dirs()
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("slots"), list):
                changed = False
                for s in data["slots"]:
                    if "specialty" not in s:
                        s["specialty"] = SPECIALTY_DEFAULTS.get(s.get("id"), "coding")
                        changed = True
                    if "reserved" not in s:
                        s["reserved"] = (s.get("id") == 2)
                        changed = True
                if changed:
                    save_config(data)
                return data
        except (OSError, ValueError):
            pass
    cfg = {"theme": "sekai-eter", "default_cwd": str(Path.home()), "slots": DEFAULT_SLOTS}
    save_config(cfg)
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    ensure_dirs()
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CONFIG_FILE)


def profile_dir(slot_id: int) -> Path:
    d = PROFILES_DIR / f"slot-{slot_id}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def send_desktop_notify(title: str, body: str, urgency: str = "normal") -> None:
    if not NOTIFY_BIN:
        return
    try:
        subprocess.Popen(
            [NOTIFY_BIN, "-a", ".eter Swarm", "-u", urgency, "-t", "4200", title, body[:180]],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


def read_slot_models(slot_id: int) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    slot_cache = profile_dir(slot_id) / "models_cache.json"
    paths = (slot_cache,) if slot_cache.exists() else (GLOBAL_CODEX_MODELS,)
    for path in paths:
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            raw_models = data.get("models", []) if isinstance(data, dict) else data
            for m in raw_models:
                if not isinstance(m, dict) or m.get("visibility") == "hide":
                    continue
                slug = m.get("slug") or m.get("id")
                if not slug or slug in merged:
                    continue
                efforts = [
                    e.get("effort") if isinstance(e, dict) else str(e)
                    for e in (m.get("supported_reasoning_levels") or [])
                ]
                merged[slug] = {
                    "slug": slug,
                    "display_name": m.get("display_name") or slug,
                    "description": (m.get("description") or "").strip(),
                    "context_window": m.get("context_window") or 0,
                    "default_effort": m.get("default_reasoning_level") or "medium",
                    "efforts": efforts or ["low", "medium", "high"],
                }
                order.append(slug)
        except (OSError, ValueError):
            continue
    if order:
        return [merged[s] for s in order]
    return [
        {
            "slug": "gpt-6.3-astra",
            "display_name": "GPT-6.3-Astra",
            "description": "Our most capable and intuitive model.",
            "context_window": 272000,
            "default_effort": "low",
            "efforts": ["low", "medium", "high", "xhigh", "max", "ultra", "persistent"],
        }
    ]


def supervisor_recommend(
    slot_cfg: dict[str, Any],
    available_models: list[dict[str, Any]],
    task_kind: str | None = None,
    prompt_hint: str = "",
    has_images: bool = False,
) -> dict[str, Any]:
    slugs = [m["slug"] for m in available_models]
    by_slug = {m["slug"]: m for m in available_models}
    low_prompt = (prompt_hint or "").lower()
    specialty = (task_kind or slot_cfg.get("specialty") or "coding").lower()

    is_deep = any(
        k in low_prompt
        for k in ("arquitectura", "audita", "auditor", "refactor", "seguridad", "plan", "debug", "migración", "diseña")
    )
    is_visual = has_images or any(
        k in low_prompt
        for k in ("ui", "ux", "css", "qml", "diseño", "interfaz", "visual", "tema", "layout", "captura")
    )
    is_quick = any(
        k in low_prompt
        for k in ("prueba rápida", "resumen", "docs", "readme", "rápido", "breve", "commit", "typo")
    )

    if is_visual and specialty not in ("audit",):
        effective_kind = "visual"
    elif is_quick:
        effective_kind = "ops"
    elif is_deep:
        effective_kind = "architecture" if specialty != "audit" else "audit"
    else:
        effective_kind = specialty

    ladders = {
        "architecture": ["gpt-6.3-astra", "gpt-6.2-astra", "gpt-6-astra", "gpt-6.2-sol", "gpt-6.1-sol"],
        "audit": ["gpt-6.3-astra", "gpt-6.2-astra", "gpt-6-astra", "gpt-6.2-sol", "gpt-6.1-sol"],
        "visual": ["gpt-6.1-terra", "gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-sol"],
        "coding": ["gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.3-astra", "gpt-6-astra", "gpt-6-sol"],
        "ops": ["gpt-6-luna", "gpt-6.2-sol", "gpt-6.1-sol", "gpt-5.6-luna"],
    }
    effort_map = {"architecture": "high", "audit": "high", "visual": "medium", "coding": "medium", "ops": "low"}
    reason_map = {
        "architecture": "Razonamiento profundo de arquitectura/planificación (Astra + esfuerzo Alto).",
        "audit": "Análisis crítico de bugs, seguridad y QA (Astra + esfuerzo Alto).",
        "visual": "Comprensión visual/UI y contexto de 500k (Terra + esfuerzo Medio).",
        "coding": "Velocidad y precisión en código con 500k de contexto (Sol + esfuerzo Medio).",
        "ops": "Eficiencia de cuota para tareas rápidas, docs y Git (Luna + esfuerzo Bajo).",
    }

    if slot_cfg.get("reserved"):
        preferred = ["gpt-6-luna", "gpt-6.1-terra", "gpt-6.1-sol"]
        chosen_slug = next((s for s in preferred if s in by_slug), slugs[0])
        chosen_effort = "low"
        reason = "Unidad marcada en reserva (baja cuota): modelo ligero + esfuerzo Bajo."
    else:
        ladder = ladders.get(effective_kind, ladders["coding"])
        chosen_slug = next((s for s in ladder if s in by_slug), slugs[0])
        chosen_effort = effort_map.get(effective_kind, "medium")
        if is_deep and effective_kind in ("architecture", "audit") and "xhigh" in by_slug[chosen_slug]["efforts"]:
            if any(k in low_prompt for k in ("profundo", "crítico", "completo", "integral")):
                chosen_effort = "xhigh"
        reason = reason_map.get(effective_kind, reason_map["coding"])

    model_info = by_slug[chosen_slug]
    if chosen_effort not in model_info["efforts"]:
        chosen_effort = model_info["default_effort"]

    return {
        "model": chosen_slug,
        "display_name": model_info["display_name"],
        "effort": chosen_effort,
        "context_window": model_info["context_window"],
        "reason": reason,
        "kind": effective_kind,
    }


def check_slot_auth(slot_id: int) -> dict[str, Any]:
    pdir = profile_dir(slot_id)
    env = os.environ.copy()
    env["CODEX_HOME"] = str(pdir)
    if not Path(CODEX_BIN).exists():
        return {"logged_in": False, "detail": "codex CLI no encontrado"}
    try:
        res = subprocess.run([CODEX_BIN, "login", "status"], env=env, capture_output=True, text=True, timeout=4)
        out = (res.stdout + " " + res.stderr).strip()
        low = out.lower()
        logged_in = res.returncode == 0 and ("logged in" in low or "authenticated" in low)
        return {"logged_in": logged_in, "detail": out or ("Conectada" if logged_in else "Sin sesión")}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"logged_in": False, "detail": str(exc)}


def git_repo_root(cwd: str) -> Path | None:
    try:
        res = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=3)
        if res.returncode == 0 and res.stdout.strip():
            return Path(res.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def create_worktree(repo: Path, slot_id: int, run_id: str) -> tuple[Path, str]:
    branch = f"swarm/slot-{slot_id}-{run_id[:6]}"
    wt_path = WORKTREES_DIR / f"slot-{slot_id}-{run_id[:6]}"
    if wt_path.exists():
        shutil.rmtree(wt_path, ignore_errors=True)
    res = subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-b", branch, str(wt_path), "HEAD"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if res.returncode != 0:
        raise RuntimeError(f"git worktree add falló: {res.stderr.strip()}")
    return wt_path, branch


def get_worktree_diff(wt_path: Path) -> dict[str, Any]:
    if not wt_path.exists():
        return {"status": "", "diff": "", "files": 0}
    try:
        st = subprocess.run(["git", "-C", str(wt_path), "status", "--short"], capture_output=True, text=True, timeout=5).stdout
        df = subprocess.run(["git", "-C", str(wt_path), "diff", "HEAD"], capture_output=True, text=True, timeout=8).stdout
        lines = [ln for ln in st.splitlines() if ln.strip()]
        return {"status": st, "diff": df, "files": len(lines)}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "", "diff": f"Error leyendo diff: {exc}", "files": 0}


def cleanup_worktree(repo: Path, wt_path: Path, branch: str | None) -> None:
    try:
        subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(wt_path)], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass
    if wt_path.exists():
        shutil.rmtree(wt_path, ignore_errors=True)
    if branch:
        try:
            subprocess.run(["git", "-C", str(repo), "branch", "-D", branch], capture_output=True, text=True, timeout=6)
        except (OSError, subprocess.SubprocessError):
            pass


@dataclass
class SlotRuntime:
    slot_id: int
    status: str = "idle"
    run_id: str | None = None
    mission_id: str | None = None
    kanban_id: str | None = None
    thread_id: str | None = None
    prompt: str = ""
    cwd: str = ""
    active_model: str = ""
    active_effort: str = ""
    routing_reason: str = ""
    usage: dict[str, int] = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0})
    worktree_path: str | None = None
    worktree_branch: str | None = None
    repo_root: str | None = None
    started_at: float | None = None
    finished_at: float | None = None
    exit_code: int | None = None
    last_message: str = ""
    events: list[dict[str, Any]] = field(default_factory=list)
    process: asyncio.subprocess.Process | None = None
    done_event: asyncio.Event | None = None
    auth: dict[str, Any] = field(default_factory=lambda: {"logged_in": False, "detail": "Verificando..."})

    def to_public(self) -> dict[str, Any]:
        return {
            "slot_id": self.slot_id,
            "status": self.status,
            "run_id": self.run_id,
            "mission_id": self.mission_id,
            "kanban_id": self.kanban_id,
            "thread_id": self.thread_id,
            "prompt": self.prompt,
            "cwd": self.cwd,
            "active_model": self.active_model,
            "active_effort": self.active_effort,
            "routing_reason": self.routing_reason,
            "usage": self.usage,
            "worktree_path": self.worktree_path,
            "worktree_branch": self.worktree_branch,
            "repo_root": self.repo_root,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "exit_code": self.exit_code,
            "last_message": self.last_message,
            "events": self.events[-120:],
            "auth": self.auth,
        }


class SwarmHub:
    def __init__(self) -> None:
        self.config = load_config()
        self.runtimes: dict[int, SlotRuntime] = {
            s["id"]: SlotRuntime(slot_id=s["id"]) for s in self.config["slots"]
        }
        self._restore_from_db()
        self.pipelines: list[dict[str, Any]] = []
        self.clients: set[WebSocket] = set()

    def _restore_from_db(self) -> None:
        latest = db.get_latest_runs_by_slot()
        for sid, row in latest.items():
            rt = self.runtimes.get(sid)
            if not rt:
                continue
            rt.run_id = row.get("run_id")
            rt.thread_id = row.get("thread_id")
            rt.active_model = row.get("model") or ""
            rt.active_effort = row.get("effort") or ""
            rt.routing_reason = row.get("routing_reason") or ""
            rt.cwd = row.get("cwd") or ""
            rt.last_message = row.get("last_message") or ""
            rt.exit_code = row.get("exit_code")
            rt.usage = {
                "input_tokens": int(row.get("input_tokens") or 0),
                "output_tokens": int(row.get("output_tokens") or 0),
            }
            wt = row.get("worktree_path")
            if wt and Path(wt).exists():
                rt.worktree_path = wt
                rt.worktree_branch = row.get("worktree_branch")
                repo = git_repo_root(wt)
                rt.repo_root = str(repo) if repo else None
            rt.status = row.get("status") if row.get("status") in ("done", "error", "stopped") else "idle"

    async def broadcast(self, payload: dict[str, Any]) -> None:
        if not self.clients:
            return
        msg = json.dumps(payload, ensure_ascii=False)
        dead: list[WebSocket] = []
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    def get_slot_cfg(self, slot_id: int) -> dict[str, Any]:
        for s in self.config["slots"]:
            if s["id"] == slot_id:
                return s
        raise HTTPException(status_code=404, detail=f"Slot {slot_id} no existe")

    async def refresh_auth(self, slot_id: int | None = None) -> None:
        ids = [slot_id] if slot_id else list(self.runtimes.keys())
        loop = asyncio.get_running_loop()
        for sid in ids:
            rt = self.runtimes[sid]
            rt.auth = await loop.run_in_executor(None, check_slot_auth, sid)
        await self.broadcast({"type": "state", "state": self.snapshot()})

    def snapshot(self) -> dict[str, Any]:
        totals = db.get_slot_totals()
        slots_out = []
        for s in self.config["slots"]:
            avail = read_slot_models(s["id"])
            rec = supervisor_recommend(s, avail)
            slots_out.append(
                {
                    **s,
                    "available_models": avail,
                    "recommended": rec,
                    "totals": totals.get(s["id"], {"runs": 0, "input_tokens": 0, "output_tokens": 0}),
                    "runtime": self.runtimes[s["id"]].to_public(),
                }
            )
        return {
            "config": self.config,
            "slots": slots_out,
            "recent_runs": db.get_recent_runs(25),
            "kanban": db.list_kanban(),
            "pipelines": self.pipelines[-10:],
            "codex_bin": CODEX_BIN,
            "eter_theme": read_eter_theme(),
        }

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
        mission_id: str | None = None,
        kanban_id: str | None = None,
    ) -> dict[str, Any]:
        scfg = self.get_slot_cfg(slot_id)
        rt = self.runtimes[slot_id]
        if rt.status == "running" and rt.process is not None:
            raise HTTPException(status_code=409, detail=f"Slot {slot_id} ya está ejecutando una tarea")

        img_list = [str(Path(p).expanduser().resolve()) for p in (images or []) if p and Path(p).expanduser().exists()]
        avail = read_slot_models(slot_id)
        rec = supervisor_recommend(scfg, avail, prompt_hint=prompt, has_images=bool(img_list))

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

        if reuse_existing_worktree and rt.worktree_path and Path(rt.worktree_path).exists():
            eff_cwd = Path(rt.worktree_path)
            wt_path: Path | None = eff_cwd
            wt_branch = rt.worktree_branch
            repo = Path(rt.repo_root) if rt.repo_root else git_repo_root(str(eff_cwd))
        else:
            work_dir = Path(cwd).expanduser().resolve()
            if not work_dir.exists() or not work_dir.is_dir():
                raise HTTPException(status_code=400, detail=f"Directorio inválido: {cwd}")
            eff_cwd = work_dir
            wt_path = None
            wt_branch = None
            repo = git_repo_root(str(work_dir))
            if use_worktree and repo is not None:
                wt_path, wt_branch = create_worktree(repo, slot_id, run_id)
                eff_cwd = wt_path

        resume_tid = rt.thread_id if resume else None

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
        rt.repo_root = str(repo) if repo else None
        rt.started_at = time.time()
        rt.finished_at = None
        rt.exit_code = None
        rt.last_message = ""
        rt.done_event = asyncio.Event()
        rt.events = [
            {
                "ts": time.time(),
                "kind": "system",
                "text": (
                    f"{'Continuando hilo' if resume_tid else 'Iniciando'} {scfg['code']} · {chosen_model} ({chosen_effort})"
                    + (f" · {len(img_list)} img" if img_list else "")
                    + (f" [worktree {wt_branch}]" if wt_branch else "")
                ),
            }
        ]

        if kanban_id:
            db.update_kanban_fields(kanban_id, column_name="running", run_id=run_id, slot_id=slot_id)

        await self.broadcast({"type": "slot_update", "slot": rt.to_public()})
        asyncio.create_task(
            self._run_codex(rt, scfg, prompt, eff_cwd, chosen_model, chosen_effort, chosen_sandbox, img_list, resume_tid)
        )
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

    async def _run_codex(
        self,
        rt: SlotRuntime,
        scfg: dict[str, Any],
        prompt: str,
        eff_cwd: Path,
        model: str,
        effort: str,
        sandbox: str,
        images: list[str],
        resume_tid: str | None,
    ) -> None:
        last_msg_file = RUNS_DIR / f"slot-{rt.slot_id}-{rt.run_id}-last.md"
        if resume_tid:
            cmd = [CODEX_BIN, "exec", "resume", "--json", "--skip-git-repo-check", "-o", str(last_msg_file)]
            if model:
                cmd.extend(["-m", model])
            if effort in VALID_EFFORTS:
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            for img in images:
                cmd.extend(["-i", img])
            cmd.extend([resume_tid, "-"])
        else:
            cmd = [
                CODEX_BIN,
                "exec",
                "--json",
                "-C",
                str(eff_cwd),
                "-s",
                sandbox,
                "--skip-git-repo-check",
                "-o",
                str(last_msg_file),
            ]
            if model:
                cmd.extend(["-m", model])
            if effort in VALID_EFFORTS:
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            for img in images:
                cmd.extend(["-i", img])
            cmd.append("-")

        env = os.environ.copy()
        env["CODEX_HOME"] = str(profile_dir(rt.slot_id))
        env["NO_COLOR"] = "1"

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=str(eff_cwd),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            rt.process = proc
            if proc.stdin:
                proc.stdin.write(prompt.encode("utf-8"))
                await proc.stdin.drain()
                proc.stdin.close()

            async def read_stdout() -> None:
                assert proc.stdout is not None
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    raw = line.decode("utf-8", errors="replace").strip()
                    if not raw:
                        continue
                    ev, meta = parse_codex_jsonl(raw)
                    if meta.get("model"):
                        rt.active_model = meta["model"]
                    if meta.get("thread_id"):
                        rt.thread_id = meta["thread_id"]
                    if meta.get("usage"):
                        rt.usage = meta["usage"]
                    rt.events.append(ev)
                    if ev.get("kind") == "assistant" and ev.get("text"):
                        rt.last_message = ev["text"]
                    await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

            async def read_stderr() -> None:
                assert proc.stderr is not None
                while True:
                    line = await proc.stderr.readline()
                    if not line:
                        break
                    raw = line.decode("utf-8", errors="replace").strip()
                    if not raw:
                        continue
                    ev = {"ts": time.time(), "kind": "stderr", "text": raw}
                    rt.events.append(ev)
                    await self.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

            await asyncio.gather(read_stdout(), read_stderr())
            rc = await proc.wait()
            rt.exit_code = rc
            if last_msg_file.exists():
                txt = last_msg_file.read_text(encoding="utf-8", errors="replace").strip()
                if txt:
                    rt.last_message = txt
            if rt.status != "stopped":
                rt.status = "done" if rc == 0 else "error"
        except Exception as exc:
            rt.status = "error"
            rt.events.append({"ts": time.time(), "kind": "stderr", "text": f"Excepción: {exc}"})
        finally:
            rt.process = None
            rt.finished_at = time.time()
            db.save_run(
                {
                    "run_id": rt.run_id,
                    "mission_id": rt.mission_id,
                    "slot_id": rt.slot_id,
                    "thread_id": rt.thread_id,
                    "model": rt.active_model,
                    "effort": rt.active_effort,
                    "routing_reason": rt.routing_reason,
                    "status": rt.status,
                    "exit_code": rt.exit_code,
                    "input_tokens": rt.usage.get("input_tokens", 0),
                    "output_tokens": rt.usage.get("output_tokens", 0),
                    "cwd": rt.cwd,
                    "worktree_path": rt.worktree_path,
                    "worktree_branch": rt.worktree_branch,
                    "prompt": rt.prompt[:2000],
                    "last_message": rt.last_message[:12000],
                    "started_at": rt.started_at,
                    "finished_at": rt.finished_at,
                }
            )
            if rt.kanban_id:
                next_col = "review" if rt.status == "done" else "backlog"
                db.update_kanban_fields(rt.kanban_id, column_name=next_col)
            if rt.status == "done":
                send_desktop_notify(
                    f"{scfg['code']} · {scfg['name']} terminó",
                    f"{rt.active_model} ({rt.active_effort}) — {(rt.last_message or 'Listo')[:120]}",
                )
            elif rt.status == "error":
                send_desktop_notify(f"{scfg['code']} falló", f"Exit {rt.exit_code}", urgency="critical")
            if rt.done_event:
                rt.done_event.set()
            await self.broadcast({"type": "state", "state": self.snapshot()})

    async def stop_slot(self, slot_id: int) -> dict[str, Any]:
        rt = self.runtimes.get(slot_id)
        if not rt:
            raise HTTPException(status_code=404, detail="Slot no existe")
        if rt.process is not None and rt.process.returncode is None:
            rt.status = "stopped"
            try:
                rt.process.terminate()
                await asyncio.wait_for(rt.process.wait(), timeout=3)
            except Exception:
                try:
                    rt.process.kill()
                except Exception:
                    pass
            rt.events.append({"ts": time.time(), "kind": "system", "text": "Detenido por el supervisor."})
            await self.broadcast({"type": "slot_update", "slot": rt.to_public()})
        return {"slot_id": slot_id, "status": rt.status}

    async def run_pipeline(
        self,
        title: str,
        goal: str,
        cwd: str,
        planner_slot: int,
        builder_slot: int,
        qa_slot: int,
        images: list[str],
    ) -> dict[str, Any]:
        pid = uuid.uuid4().hex[:8]
        pipe = {
            "id": pid,
            "title": title,
            "status": "running",
            "stage": "plan",
            "planner_slot": planner_slot,
            "builder_slot": builder_slot,
            "qa_slot": qa_slot,
            "started_at": time.time(),
            "summary": "",
        }
        self.pipelines.append(pipe)
        await self.broadcast({"type": "state", "state": self.snapshot()})

        async def _exec() -> None:
            try:
                # Stage 1: Architect plans (read-only)
                pipe["stage"] = f"1/3 Planificando (Slot {planner_slot})"
                await self.broadcast({"type": "state", "state": self.snapshot()})
                await self.dispatch_slot(
                    slot_id=planner_slot,
                    prompt=(
                        f"[PIPELINE · ETAPA 1 PLANIFICACIÓN]\nObjetivo: {goal}\n\n"
                        "Inspecciona el repositorio sin editar archivos y entrega un plan concreto "
                        "(archivos a tocar, pasos exactos y criterios de verificación)."
                    ),
                    cwd=cwd,
                    use_worktree=False,
                    sandbox="read-only",
                    images=images,
                    mission_id=pid,
                )
                await self.runtimes[planner_slot].done_event.wait()
                plan_text = self.runtimes[planner_slot].last_message
                if self.runtimes[planner_slot].status != "done" or not plan_text:
                    raise RuntimeError("Etapa 1 (Plan) no completó correctamente")

                # Stage 2: Builder implements in isolated worktree
                pipe["stage"] = f"2/3 Implementando en worktree (Slot {builder_slot})"
                await self.broadcast({"type": "state", "state": self.snapshot()})
                await self.dispatch_slot(
                    slot_id=builder_slot,
                    prompt=(
                        f"[PIPELINE · ETAPA 2 IMPLEMENTACIÓN]\nObjetivo: {goal}\n\n"
                        f"Plan aprobado del Arquitecto:\n{plan_text}\n\n"
                        "Implementa los cambios en este worktree y ejecuta validaciones."
                    ),
                    cwd=cwd,
                    use_worktree=True,
                    images=images,
                    mission_id=pid,
                )
                await self.runtimes[builder_slot].done_event.wait()
                if self.runtimes[builder_slot].status != "done":
                    raise RuntimeError("Etapa 2 (Implementación) falló")

                # Stage 3: QA audits the real diff
                pipe["stage"] = f"3/3 Auditoría QA sobre diff (Slot {qa_slot})"
                await self.broadcast({"type": "state", "state": self.snapshot()})
                wt = self.runtimes[builder_slot].worktree_path
                diff_info = get_worktree_diff(Path(wt)) if wt else {"diff": "", "status": ""}
                diff_snippet = (diff_info.get("diff") or "(sin diff)")[:10000]
                await self.dispatch_slot(
                    slot_id=qa_slot,
                    prompt=(
                        f"[PIPELINE · ETAPA 3 AUDITORÍA QA]\nObjetivo: {goal}\n\n"
                        f"Diff generado por Slot {builder_slot}:\n```diff\n{diff_snippet}\n```\n\n"
                        "Audita bugs, seguridad, regresiones y da un veredicto claro: APROBADO o CAMBIOS REQUERIDOS."
                    ),
                    cwd=wt or cwd,
                    use_worktree=False,
                    sandbox="read-only",
                    mission_id=pid,
                )
                await self.runtimes[qa_slot].done_event.wait()
                pipe["status"] = "done"
                pipe["stage"] = "Completado"
                pipe["summary"] = (self.runtimes[qa_slot].last_message or "")[:240]
                send_desktop_notify(f"Pipeline completado · {title}", pipe["summary"] or "Listo para revisar en Comparador & Diffs")
            except Exception as exc:
                pipe["status"] = "error"
                pipe["stage"] = f"Error: {exc}"
                send_desktop_notify(f"Pipeline con error · {title}", str(exc), urgency="critical")
            finally:
                await self.broadcast({"type": "state", "state": self.snapshot()})

        asyncio.create_task(_exec())
        return pipe


def parse_codex_jsonl(raw: str) -> tuple[dict[str, Any], dict[str, Any]]:
    now = time.time()
    meta: dict[str, Any] = {}
    try:
        obj = json.loads(raw)
    except ValueError:
        return {"ts": now, "kind": "stdout", "text": raw}, meta

    ev_type = str(obj.get("type", "event"))
    if isinstance(obj.get("model"), str):
        meta["model"] = obj["model"]
    if isinstance(obj.get("thread_id"), str):
        meta["thread_id"] = obj["thread_id"]
    item = obj.get("item") if isinstance(obj.get("item"), dict) else None

    if item:
        itype = item.get("type", "")
        if itype in ("agent_message", "message"):
            text = item.get("text") or ""
            if not text and isinstance(item.get("content"), list):
                text = "\n".join(c.get("text", "") for c in item["content"] if isinstance(c, dict))
            return {"ts": now, "kind": "assistant", "text": text or raw}, meta
        if itype == "reasoning":
            return {"ts": now, "kind": "reasoning", "text": item.get("text", "")}, meta
        if itype in ("command_execution", "tool_call"):
            cmd = item.get("command") or item.get("name") or itype
            status = item.get("status", "")
            return {"ts": now, "kind": "tool", "text": f"{cmd} [{status}]".strip()}, meta
        if itype == "file_change":
            changes = item.get("changes") or []
            paths = ", ".join(c.get("path", "") for c in changes if isinstance(c, dict))
            return {"ts": now, "kind": "file", "text": f"Archivos: {paths or 'actualizados'}"}, meta

    if ev_type == "error":
        return {"ts": now, "kind": "stderr", "text": obj.get("message") or raw}, meta
    if ev_type == "turn.completed":
        usage = obj.get("usage") or {}
        in_tok = int(usage.get("input_tokens", 0))
        out_tok = int(usage.get("output_tokens", 0))
        meta["usage"] = {"input_tokens": in_tok, "output_tokens": out_tok}
        return {"ts": now, "kind": "system", "text": f"Turno completado (in:{in_tok} · out:{out_tok} tokens)"}, meta
    return {"ts": now, "kind": "event", "text": ev_type}, meta


def read_eter_theme() -> dict[str, str]:
    if ETER_THEME_FILE.exists():
        try:
            return json.loads(ETER_THEME_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {"name": "evernight", "c1": "#c08cf2", "c2": "#8ea3ff", "c3": "#ff75ac", "border": "#c8b6ff"}


hub = SwarmHub()
app = FastAPI(title=".eter Swarm Mission Control v2")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class SlotUpdateReq(BaseModel):
    name: str | None = None
    role: str | None = None
    specialty: str | None = None
    model: str | None = None
    effort: str | None = None
    sandbox: str | None = None
    accent: str | None = None
    reserved: bool | None = None


class DispatchReq(BaseModel):
    prompt: str = Field(..., min_length=1)
    cwd: str | None = None
    use_worktree: bool = False
    resume: bool = False
    images: list[str] = Field(default_factory=list)
    model: str | None = None
    effort: str | None = None
    sandbox: str | None = None
    auto_route: bool = True


class MissionReq(BaseModel):
    title: str = "Misión Swarm"
    mode: str = "broadcast"
    cwd: str | None = None
    use_worktree: bool = False
    auto_route: bool = True
    images: list[str] = Field(default_factory=list)
    slots: list[int] = Field(default_factory=lambda: [1, 3, 4, 5])
    prompt: str = ""
    per_slot_prompts: dict[str, str] = Field(default_factory=dict)


class DiffFeedbackReq(BaseModel):
    feedback: str = Field(..., min_length=1)


class UploadImageReq(BaseModel):
    filename: str = "captura.png"
    data_url: str


class KanbanCreateReq(BaseModel):
    title: str = Field(..., min_length=1)
    prompt: str = Field(..., min_length=1)
    slot_id: int = 1
    cwd: str | None = None
    use_worktree: bool = True


class KanbanPatchReq(BaseModel):
    column_name: str | None = None
    slot_id: int | None = None
    title: str | None = None
    prompt: str | None = None


class PipelineReq(BaseModel):
    title: str = "Pipeline 3-Etapas"
    goal: str = Field(..., min_length=1)
    cwd: str | None = None
    planner_slot: int = 1
    builder_slot: int = 3
    qa_slot: int = 4
    images: list[str] = Field(default_factory=list)


class SettingsReq(BaseModel):
    theme: str | None = None
    default_cwd: str | None = None


@app.on_event("startup")
async def on_startup() -> None:
    asyncio.create_task(hub.refresh_auth())


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/state")
async def api_state() -> dict[str, Any]:
    return hub.snapshot()


@app.post("/api/auth/refresh")
async def api_refresh_auth(slot_id: int | None = None) -> dict[str, Any]:
    await hub.refresh_auth(slot_id)
    return {"ok": True, "slots": {k: v.auth for k, v in hub.runtimes.items()}}


@app.post("/api/settings")
async def api_settings(req: SettingsReq) -> dict[str, Any]:
    if req.theme:
        hub.config["theme"] = req.theme
    if req.default_cwd:
        hub.config["default_cwd"] = req.default_cwd
    save_config(hub.config)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "config": hub.config}


@app.post("/api/uploads")
async def api_upload_image(req: UploadImageReq) -> dict[str, Any]:
    if "," not in req.data_url or not req.data_url.startswith("data:image/"):
        raise HTTPException(status_code=400, detail="Solo se aceptan imágenes en data URL")
    header, b64 = req.data_url.split(",", 1)
    ext = "png"
    if "jpeg" in header or "jpg" in header:
        ext = "jpg"
    elif "webp" in header:
        ext = "webp"
    raw = base64.b64decode(b64)
    if len(raw) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Imagen demasiado grande (máx 12 MB)")
    fname = f"img-{int(time.time())}-{uuid.uuid4().hex[:6]}.{ext}"
    out_path = UPLOADS_DIR / fname
    out_path.write_bytes(raw)
    return {"ok": True, "path": str(out_path), "name": req.filename or fname}


@app.patch("/api/slots/{slot_id}")
async def api_update_slot(slot_id: int, req: SlotUpdateReq) -> dict[str, Any]:
    scfg = hub.get_slot_cfg(slot_id)
    for field_name in ("name", "role", "specialty", "model", "effort", "sandbox", "accent", "reserved"):
        val = getattr(req, field_name)
        if val is not None:
            scfg[field_name] = val
    save_config(hub.config)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True, "slot": scfg}


@app.post("/api/slots/{slot_id}/login")
async def api_slot_login(slot_id: int) -> dict[str, Any]:
    scfg = hub.get_slot_cfg(slot_id)
    pdir = profile_dir(slot_id)
    kitty = shutil.which("kitty")
    if not kitty:
        raise HTTPException(status_code=500, detail="kitty no encontrado; corre: eter-swarm login " + str(slot_id))
    cmd = (
        f'echo "=== Login .eter Swarm · {scfg["code"]} ({scfg["name"]}) ===";'
        f'echo "CODEX_HOME={pdir}";'
        f'CODEX_HOME="{pdir}" "{CODEX_BIN}" login;'
        f'echo ""; echo "Listo. Cierra esta ventana y pulsa Verificar 5 cuentas."'
    )
    subprocess.Popen([kitty, "--title", f"Swarm Login · {scfg['code']}", "-e", "bash", "-c", cmd])
    return {"ok": True, "message": f"Ventana de login abierta en Kitty para {scfg['code']}"}


@app.post("/api/slots/{slot_id}/dispatch")
async def api_dispatch_slot(slot_id: int, req: DispatchReq) -> dict[str, Any]:
    cwd = req.cwd or hub.config.get("default_cwd") or str(Path.home())
    res = await hub.dispatch_slot(
        slot_id=slot_id,
        prompt=req.prompt,
        cwd=cwd,
        use_worktree=req.use_worktree,
        resume=req.resume,
        images=req.images,
        model=req.model,
        effort=req.effort,
        sandbox=req.sandbox,
        auto_route=req.auto_route,
    )
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return res


@app.post("/api/slots/{slot_id}/diff-feedback")
async def api_diff_feedback(slot_id: int, req: DiffFeedbackReq) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt:
        raise HTTPException(status_code=404, detail="Slot no existe")
    cwd = rt.worktree_path or rt.cwd or hub.config.get("default_cwd") or str(Path.home())
    prompt = (
        "[CORRECCIÓN SOBRE DIFF DEL SUPERVISOR]\n"
        f"Aplica la siguiente corrección sobre tus cambios actuales en este workspace:\n\n{req.feedback.strip()}"
    )
    return await hub.dispatch_slot(
        slot_id=slot_id,
        prompt=prompt,
        cwd=cwd,
        use_worktree=False,
        reuse_existing_worktree=bool(rt.worktree_path),
        resume=bool(rt.thread_id),
        auto_route=True,
    )


@app.post("/api/missions")
async def api_mission(req: MissionReq) -> dict[str, Any]:
    cwd = req.cwd or hub.config.get("default_cwd") or str(Path.home())
    mission_id = uuid.uuid4().hex[:8]
    launched, errors = [], []

    for sid in req.slots:
        if req.mode == "team":
            slot_prompt = req.per_slot_prompts.get(str(sid), "").strip()
            if not slot_prompt and req.prompt.strip():
                scfg = hub.get_slot_cfg(sid)
                slot_prompt = f"[Rol asignado: {scfg['role']}]\n\n{req.prompt.strip()}"
        else:
            slot_prompt = req.prompt.strip()
        if not slot_prompt:
            continue
        try:
            r = await hub.dispatch_slot(
                slot_id=sid,
                prompt=slot_prompt,
                cwd=cwd,
                use_worktree=req.use_worktree,
                images=req.images,
                auto_route=req.auto_route,
                mission_id=mission_id,
            )
            launched.append(r)
        except HTTPException as exc:
            errors.append({"slot_id": sid, "error": exc.detail})

    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"mission_id": mission_id, "launched": launched, "errors": errors}


@app.post("/api/pipeline")
async def api_pipeline(req: PipelineReq) -> dict[str, Any]:
    cwd = req.cwd or hub.config.get("default_cwd") or str(Path.home())
    return await hub.run_pipeline(
        title=req.title,
        goal=req.goal,
        cwd=cwd,
        planner_slot=req.planner_slot,
        builder_slot=req.builder_slot,
        qa_slot=req.qa_slot,
        images=req.images,
    )


@app.get("/api/kanban")
async def api_kanban_list() -> dict[str, Any]:
    return {"tasks": db.list_kanban()}


@app.post("/api/kanban")
async def api_kanban_create(req: KanbanCreateReq) -> dict[str, Any]:
    task = db.upsert_kanban(
        {
            "id": uuid.uuid4().hex[:8],
            "title": req.title.strip(),
            "prompt": req.prompt.strip(),
            "column_name": "backlog",
            "slot_id": req.slot_id,
            "cwd": req.cwd or hub.config.get("default_cwd") or str(Path.home()),
            "use_worktree": 1 if req.use_worktree else 0,
            "run_id": None,
        }
    )
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return task


@app.patch("/api/kanban/{task_id}")
async def api_kanban_patch(task_id: str, req: KanbanPatchReq) -> dict[str, Any]:
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    task = db.update_kanban_fields(task_id, **updates)
    if not task:
        raise HTTPException(status_code=404, detail="Tarea no encontrada")
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return task


@app.post("/api/kanban/{task_id}/launch")
async def api_kanban_launch(task_id: str) -> dict[str, Any]:
    tasks = [t for t in db.list_kanban() if t["id"] == task_id]
    if not tasks:
        raise HTTPException(status_code=404, detail="Tarea no encontrada")
    t = tasks[0]
    res = await hub.dispatch_slot(
        slot_id=int(t["slot_id"]),
        prompt=t["prompt"],
        cwd=t["cwd"],
        use_worktree=bool(t["use_worktree"]),
        auto_route=True,
        kanban_id=task_id,
    )
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return res


@app.delete("/api/kanban/{task_id}")
async def api_kanban_delete(task_id: str) -> dict[str, Any]:
    db.delete_kanban(task_id)
    await hub.broadcast({"type": "state", "state": hub.snapshot()})
    return {"ok": True}


@app.post("/api/slots/{slot_id}/stop")
async def api_stop_slot(slot_id: int) -> dict[str, Any]:
    return await hub.stop_slot(slot_id)


@app.post("/api/stop-all")
async def api_stop_all() -> dict[str, Any]:
    return {"ok": True, "results": [await hub.stop_slot(sid) for sid in list(hub.runtimes.keys())]}


@app.get("/api/slots/{slot_id}/diff")
async def api_slot_diff(slot_id: int) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt:
        raise HTTPException(status_code=404, detail="Slot no existe")
    target = Path(rt.worktree_path) if rt.worktree_path else (Path(rt.cwd) if rt.cwd else None)
    if not target or not target.exists():
        return {"status": "", "diff": "", "files": 0, "worktree": False}
    info = get_worktree_diff(target)
    info["worktree"] = bool(rt.worktree_path)
    info["branch"] = rt.worktree_branch
    return info


@app.post("/api/slots/{slot_id}/worktree/apply")
async def api_apply_worktree(slot_id: int) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt or not rt.worktree_path or not rt.repo_root:
        raise HTTPException(status_code=400, detail="Este slot no tiene un worktree activo")
    info = get_worktree_diff(Path(rt.worktree_path))
    if not info["diff"].strip():
        return {"ok": True, "message": "No hay cambios para aplicar"}
    res = subprocess.run(
        ["git", "-C", rt.repo_root, "apply", "--whitespace=nowarn", "-"],
        input=info["diff"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if res.returncode != 0:
        raise HTTPException(status_code=409, detail=f"git apply falló: {res.stderr.strip()}")
    return {"ok": True, "message": f"Parche de Slot {slot_id} aplicado en {rt.repo_root}"}


@app.post("/api/slots/{slot_id}/worktree/cleanup")
async def api_cleanup_worktree(slot_id: int) -> dict[str, Any]:
    rt = hub.runtimes.get(slot_id)
    if not rt or not rt.worktree_path or not rt.repo_root:
        return {"ok": True, "message": "Sin worktree activo"}
    cleanup_worktree(Path(rt.repo_root), Path(rt.worktree_path), rt.worktree_branch)
    rt.worktree_path = None
    rt.worktree_branch = None
    await hub.broadcast({"type": "slot_update", "slot": rt.to_public()})
    return {"ok": True, "message": f"Worktree de Slot {slot_id} eliminado"}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    hub.clients.add(ws)
    try:
        await ws.send_text(json.dumps({"type": "state", "state": hub.snapshot()}, ensure_ascii=False))
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(ws)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="127.0.0.1", port=7700, reload=False)
