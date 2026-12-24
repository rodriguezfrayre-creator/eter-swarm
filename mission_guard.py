"""Ephemeral worker guard. No commands, arguments or stdout written to the DB."""

import asyncio
import hashlib
import json
import os


class StopLoop(RuntimeError):
    pass


class Guard:
    def __init__(self):
        self.tail = b""
        self.seen = 0
        self.last = None
        self.offset = 0

    def feed(self, chunk):
        lines = (self.tail + chunk).split(b"\n")
        self.tail = lines.pop()[-524288:]
        for line in lines:
            if len(line) > 524288:
                self.last = None
                continue
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(event, dict):
                continue
            kind = event.get("type")
            item = event.get("item") or {}
            part = event.get("part") or {}
            if not isinstance(item, dict) or not isinstance(part, dict):
                continue
            if kind == "item.completed" and item.get("type") == "command_execution":
                self.detect(
                    item.get("command"),
                    item.get("aggregated_output"),
                    item.get("exit_code"),
                )
            elif kind == "tool_use" and isinstance(part.get("state"), dict):
                state = part["state"]
                if state.get("status") in ("completed", "error"):
                    self.detect(
                        [part.get("tool"), state.get("input")],
                        state.get("output") or state.get("error"),
                        state.get("status"),
                    )
            elif kind == "assistant" and isinstance(event.get("message"), dict):
                blocks = event["message"].get("content")
                for b in blocks if isinstance(blocks, list) else []:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        self.detect(
                            [b.get("name"), b.get("input")], None, None, limit=10
                        )
            elif kind == "item.completed":
                self.last = None

    def detect(self, command, output, status, limit=6):
        if not command:
            return
        digest = hashlib.sha256(
            json.dumps([command, output, status], sort_keys=True).encode()
        ).digest()
        self.seen = self.seen + 1 if self.last == digest else 1
        self.last = digest
        if self.seen >= limit:
            raise StopLoop(
                "Bucle de herramientas. Se detuvo la tarea antes de aplicar la copia."
            )

    def scan(self, stream):
        chunk = os.pread(stream.fileno(), 524288, self.offset)
        if chunk:
            self.offset += len(chunk)
            self.feed(chunk)


async def watch(coro, stream):
    job = asyncio.create_task(coro)
    guard = Guard()
    try:
        while not job.done():
            await asyncio.wait([job], timeout=1)
            guard.scan(stream)
        return await job
    finally:
        if not job.done():
            job.cancel()
        await asyncio.gather(job, return_exceptions=True)
