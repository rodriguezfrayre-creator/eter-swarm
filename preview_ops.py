"""Local-only App Preview process manager per slot (ports 8101..8106 on 127.0.0.1)."""
from __future__ import annotations

import os
import shlex
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import worker_tools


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
        if isinstance(slot_id, bool) or not isinstance(slot_id, int) or not 1 <= slot_id <= 6:
            raise ValueError("Slot de preview inválido (1..6)")
        return 8100 + slot_id

    def start(self, slot_id: int, cwd: str, command: str | None = None) -> dict[str, Any]:
        port = self.port_for(slot_id)
        target = Path(cwd).expanduser().resolve()
        if not target.exists() or not target.is_dir():
            raise ValueError(f"Directorio inválido para preview: {cwd}")
        cmd = (command or "").strip()
        if not cmd:
            static_dir = target / "static"
            serve_dir = static_dir if static_dir.is_dir() else target
            cmd = shlex.join([sys.executable, "-m", "http.server", str(port),
                              "--bind", "127.0.0.1", "--directory", str(serve_dir)])
        else:
            cmd = cmd.replace("{PORT}", str(port))

        self.stop(slot_id)
        env = worker_tools.environment(target)
        env["PORT"] = str(port)
        env["HOST"] = "127.0.0.1"
        proc = subprocess.Popen(
            ["bash", "-c", cmd],
            cwd=str(target),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        # Drain continuously: a full stderr pipe must never stall the child.
        errors: deque[bytes] = deque(maxlen=8)

        def drain() -> None:
            assert proc.stderr is not None
            try:
                while chunk := proc.stderr.read(1024):
                    errors.append(chunk)
            finally:
                proc.stderr.close()

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        item = PreviewProc(
            slot_id=slot_id,
            port=port,
            command=cmd,
            cwd=str(target),
            proc=proc,
            started_at=time.time(),
        )
        try:
            code = proc.wait(timeout=0.15)
        except subprocess.TimeoutExpired:
            pass
        else:
            reader.join(timeout=0.2)
            detail = b"".join(errors).decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Preview terminó durante el arranque (exit={code}). {detail}")
        self._procs[slot_id] = item
        return item.to_dict()

    def stop(self, slot_id: int) -> dict[str, Any]:
        item = self._procs.pop(slot_id, None)
        if item and item.is_running():
            try:
                os.killpg(os.getpgid(item.proc.pid), signal.SIGTERM)
                item.proc.wait(timeout=2.5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    os.killpg(os.getpgid(item.proc.pid), signal.SIGKILL)
                    item.proc.wait(timeout=2.5)
                except (OSError, subprocess.TimeoutExpired):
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
