"""Local-only App Preview process manager per slot (ports 8101..8106 on 127.0.0.1)."""
from __future__ import annotations

import os
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class PreviewProc:
    slot_id: int
    port: int
    command: str
    cwd: str
    proc: subprocess.Popen
    started_at: float

    def is_running(self) -> bool:
        return self.proc.poll() is None

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot_id": self.slot_id,
            "port": self.port,
            "url": f"http://127.0.0.1:{self.port}",
            "command": self.command,
            "cwd": self.cwd,
            "running": self.is_running(),
            "pid": self.proc.pid,
            "started_at": self.started_at,
        }


class PreviewManager:
    def __init__(self) -> None:
        self._procs: dict[int, PreviewProc] = {}

    def port_for(self, slot_id: int) -> int:
        return 8100 + int(slot_id)

    def start(self, slot_id: int, cwd: str, command: str | None = None) -> dict[str, Any]:
        self.stop(slot_id)
        target = Path(cwd).expanduser().resolve()
        if not target.exists() or not target.is_dir():
            raise ValueError(f"Directorio inválido para preview: {cwd}")
        port = self.port_for(slot_id)
        cmd = (command or "").strip()
        if not cmd:
            static_dir = target / "static"
            serve_dir = static_dir if static_dir.is_dir() else target
            cmd = f"python3 -m http.server {port} --bind 127.0.0.1 --directory '{serve_dir}'"
        else:
            cmd = cmd.replace("{PORT}", str(port))

        env = os.environ.copy()
        env["PORT"] = str(port)
        env["HOST"] = "127.0.0.1"
        proc = subprocess.Popen(
            ["bash", "-lc", cmd],
            cwd=str(target),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        item = PreviewProc(
            slot_id=slot_id,
            port=port,
            command=cmd,
            cwd=str(target),
            proc=proc,
            started_at=time.time(),
        )
        self._procs[slot_id] = item
        return item.to_dict()

    def stop(self, slot_id: int) -> dict[str, Any]:
        item = self._procs.pop(slot_id, None)
        if item and item.is_running():
            try:
                os.killpg(os.getpgid(item.proc.pid), signal.SIGTERM)
                item.proc.wait(timeout=2.5)
            except Exception:
                try:
                    os.killpg(os.getpgid(item.proc.pid), signal.SIGKILL)
                except Exception:
                    pass
        return {"slot_id": slot_id, "running": False}

    def status_all(self) -> dict[int, dict[str, Any]]:
        out: dict[int, dict[str, Any]] = {}
        for sid, item in list(self._procs.items()):
            if item.is_running():
                out[sid] = item.to_dict()
            else:
                self._procs.pop(sid, None)
        return out

    def stop_all(self) -> None:
        for sid in list(self._procs.keys()):
            self.stop(sid)
