"""WebSocket /ws endpoint for live .eter Swarm state and event streaming."""

import asyncio
import json
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect


def build_router(srv: Any) -> APIRouter:
    router = APIRouter()

    @router.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=64)
        queue.put_nowait(json.dumps({"type": "state", "state": srv.hub.snapshot()}, ensure_ascii=False))
        srv.hub.clients[ws] = queue

        async def send() -> None:
            try:
                while ws in srv.hub.clients:
                    message = await queue.get()
                    async with asyncio.timeout(5):
                        await ws.send_text(message)
            except TimeoutError:
                pass
            # Never skip messages silently on a congested connection.
            async with asyncio.timeout(2):
                await ws.close(code=1013)

        async def receive() -> None:
            while True:
                await ws.receive_text()

        tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (WebSocketDisconnect, OSError, TimeoutError):
            pass
        finally:
            srv.hub.clients.pop(ws, None)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    return router
