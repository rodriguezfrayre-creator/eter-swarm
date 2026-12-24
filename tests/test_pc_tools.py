"""Tests for /api/pc/screenshot and /captura chat command."""

from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

import server
from routers import pc_tools

FAKE_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_pc_screenshot_endpoint(monkeypatch):
    monkeypatch.setattr(pc_tools, "capture_pc_screenshot", AsyncMock(return_value=("captura-test.png", FAKE_PNG)))
    resp = TestClient(server.app).post("/api/pc/screenshot")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content == FAKE_PNG


def test_chat_captura_command_attaches_delivery(monkeypatch):
    monkeypatch.setattr(pc_tools, "capture_pc_screenshot", AsyncMock(return_value=("captura-test.png", FAKE_PNG)))
    client = TestClient(server.app)
    state = client.get("/api/state").json()
    resp = client.post(
        "/api/chat",
        json={
            "project_id": state["active_project"]["id"],
            "thread_id": state["thread_id"],
            "message": "/captura",
            "mode": "chat",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["captured"] is True and body["file"] == "captura-test.png"
