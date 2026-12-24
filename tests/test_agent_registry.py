import asyncio
import json
import time
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import agent_registry as registry
import chat_access
import db
import minion_routines
import server

SECRET = "demo-secret-never-serialize"


@pytest.fixture
def lab(monkeypatch, tmp_path):
    hub = server.hub
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "demo.db")
    db.init_db(default_cwd=str(tmp_path))
    monkeypatch.setattr(server, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(hub, "config", {**hub.config, "agents": []})
    monkeypatch.setattr(hub, "agent_root", tmp_path / "personal")
    monkeypatch.setattr(hub, "agent_checks", {})
    monkeypatch.setattr(hub, "agent_profile", lambda sid: tmp_path / str(sid))
    monkeypatch.setattr(hub, "broadcast", AsyncMock())
    monkeypatch.setattr(hub.coordinator, "publish", AsyncMock())
    return TestClient(server.app)


def create(c, connector="openai", n=1):
    data = {
        "name": f"Demo {n}",
        "role": "QA",
        "handle": f"@Demo{n}",
        "connector": connector,
        "model": "test" if connector in registry.HTTP else "",
    }
    return c.post(
        "/api/agents",
        json=data,
        headers={"X-Agent-Key": SECRET} if connector in registry.CLOUD else {},
    )


def test_persistence_and_separation(lab):
    a = create(lab)
    assert a.status_code == 200 and SECRET not in a.text
    assert create(lab).status_code == 409
    assert create(lab, "codex", 2).json()["slot"]["id"] == 10
    assert create(lab, "codex", 3).json()["slot"]["id"] == 11
    hub = server.hub
    hub.config = server.load_config()
    path = registry.key_file(hub, 9)
    assert path.read_text() == SECRET and path.stat().st_mode & 0o777 == 0o600
    assert SECRET not in server.CONFIG_FILE.read_text()
    response = lab.get("/api/state")
    assert SECRET not in response.text
    assert [s["id"] for s in response.json()["external_units"]] == [8, 9, 10, 11]
    assert (
        lab.patch(
            "/api/agents/9", json={"name": "A", "handle": "astra", "role": "B"}
        ).status_code
        == 409
    )
    assert lab.patch(
        "/api/agents/9", json={"name": "A", "handle": "@aaa", "role": "B"}
    ).is_success
    assert lab.get("/api/minions/9").json()["name"] == "A"
    assert lab.patch(
        "/api/agents/9/connection",
        json={"model": "new", "enabled": False},
        headers={"X-Agent-Key": "replaced"},
    ).is_success
    assert path.read_text() == "replaced"
    with pytest.raises(HTTPException, match="pausa"):
        asyncio.run(chat_access.select(hub.coordinator, 9))
    assert lab.get("/api/minions/12").status_code == 404
    assert lab.get("/api/slots/9/diff").status_code == 404


@pytest.mark.parametrize(
    "provider",
    ["opencode", "claude", "codex", "openai", "openrouter", "lmstudio", "ollama-local"],
)
def test_routed_provider(lab, monkeypatch, provider):
    hub = server.hub
    assert create(lab, provider).is_success
    monkeypatch.setattr(hub, "check_personal", AsyncMock(return_value=True))
    invoke = AsyncMock(return_value="OK")
    monkeypatch.setattr(registry.hierarchy_provider, "invoke", invoke)
    monkeypatch.setattr(chat_access, "claude_turn", invoke)
    calls = []

    def respond(conn, model, key, messages):
        calls.append((conn, model, key, messages))
        return "OK"

    monkeypatch.setattr(registry, "exchange", respond)
    for flag in ("planning", "images"):
        assert asyncio.run(chat_access.select(hub.coordinator, 9, **{flag: True})) == 9
    assert asyncio.run(chat_access.select(hub.coordinator, 9)) == 9
    opts = {
        "worker": False,
        "allow_write": False,
        "web_chat": True,
        "payload": '{"question":"hi"}',
        "system": "Test",
        "schema": None,
        "images": [],
        "cwd": "",
    }
    assert asyncio.run(hub.hierarchy_turn(9, **opts)) == "OK"
    if provider in registry.HTTP:
        assert calls[0][:3] == (
            provider,
            "test",
            SECRET if provider in registry.CLOUD else "",
        )
        assert "Demo 1" in calls[0][3][0]["content"]
    else:
        assert "Demo 1" in invoke.call_args.kwargs["system"]
        if provider == "codex":
            assert invoke.call_args.kwargs["slot"]["_profile"] == str(
                hub.agent_profile(9)
            )
    with pytest.raises(RuntimeError):
        asyncio.run(hub.hierarchy_turn(9, **{**opts, "worker": True}))


def test_scheduled_private_thread(lab, monkeypatch):
    assert create(lab).is_success
    assert create(lab, "lmstudio", 2).is_success
    monkeypatch.setattr(registry, "exchange", lambda *args: "respuesta privada")
    task = {
        "agent_id": 9,
        "title": "Tarea",
        "kind": "prompt",
        "repeat": "once",
        "at": time.time() + 300,
        "prompt": "consulta",
        "zone": "UTC",
    }
    result = lab.post("/api/minions/routines", json=task)
    assert result.is_success, result.text
    with db._conn() as con:
        con.execute(
            "UPDATE minion_routines SET at=? WHERE id=?",
            (time.time() - 2, result.json()["id"]),
        )
    asyncio.run(minion_routines.tick(server.hub))
    state = lab.get("/api/minions/9").json()
    assert state["routines"][0]["status"] == "done"
    assert state["threads"][0]["count"] >= 1
    other = lab.get("/api/minions/10").json()
    assert not other["routines"] and not other["threads"]


def test_reject_unknown_host_or_command(lab):
    data = {"name": "demo", "handle": "demo", "role": "test", "model": "m"}
    for conn in ["shell", "https://example.invalid", "openai"]:
        assert (
            lab.post("/api/agents", json={**data, "connector": conn}).status_code == 422
        )
    assert (
        lab.post(
            "/api/agents", json={**data, "connector": "codex", "command": "other"}
        ).status_code
        == 422
    )
    assert (
        lab.post(
            "/api/agents", json={**data, "connector": "codex", "model": "--help"}
        ).status_code
        == 422
    )


def test_exchange_uses_fixed_destination_and_no_redirect(monkeypatch):
    requests = []

    class Fake:
        status = 200

        def __init__(self, *args, **kwargs):
            self.host = args[0]

        def request(self, *args):
            requests.append((self.host, *args))

        def getresponse(self):
            return self

        def read(self, n):
            return json.dumps(
                {"choices": [{"message": {"content": "respuesta"}}]}
            ).encode()

        def close(self):
            pass

    monkeypatch.setattr(registry.http.client, "HTTPSConnection", Fake)
    assert (
        registry.exchange(
            "openrouter", "m", SECRET, [{"role": "user", "content": "Hola"}]
        )
        == "respuesta"
    )
    assert requests[0][:3] == ("openrouter.ai", "POST", "/api/v1/chat/completions")
    assert requests[0][-1]["Authorization"] == "Bearer " + SECRET
    Fake.status = 302
    with pytest.raises(RuntimeError, match="302"):
        registry.exchange("openai", "m", SECRET, [{"role": "user", "content": "Hola"}])
    assert len(requests) == 2
