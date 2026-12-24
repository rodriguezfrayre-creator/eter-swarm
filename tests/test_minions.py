import asyncio
import json
import time
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import chat_access
import db
import hierarchy
import minion_routines as routines
import odyssey_api
import odyssey_store as store
import server

PID = chat_access.GENERAL


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "lab.db")
    db.init_db(default_cwd=str(tmp_path))
    hub = SimpleNamespace(
        clients={},
        active_project=lambda: db.get_project(db.DEFAULT_PROJECT_ID),
        get_slot_cfg=lambda sid: {
            "name": f"Unit {sid}",
            "provider": "codex",
            "role": "QA",
        },
    )
    hub.coordinator = hierarchy.Coordinator(
        hub, AsyncMock(return_value={2: "A", 4: "B"}), AsyncMock(return_value="Listo")
    )
    app = FastAPI()
    odyssey_api.register(app, hub)
    return hub, TestClient(app)


def create(client, sid, title):
    response = client.post(
        "/api/odyssey/thread",
        json={"project_id": PID, "action": "new", "title": title, "agent_id": sid},
    )
    assert response.is_success, response.text
    return response.json()["active"]


def test_personal_threads_and_context(lab):
    hub, c = lab
    co = hub.coordinator

    async def send(tid, sid, text):
        await co.submit(
            chat_access.scope(),
            server.ChatReq(
                project_id=PID, thread_id=tid, mode="chat", message=text, agent_id=sid
            ),
        )
        await co.jobs[PID]

    a = create(c, 2, "A")
    asyncio.run(send(a, 2, "alpha"))
    for wrong in [None, 4]:
        with pytest.raises(HTTPException, match="otro minion"):
            asyncio.run(send(a, wrong, "mix"))
    b = create(c, 4, "B")
    asyncio.run(send(b, 4, "beta"))
    assert "alpha" not in co.invoke.call_args.kwargs["payload"]
    assert (
        c.post(
            "/api/odyssey/thread",
            json={"project_id": PID, "action": "switch", "thread_id": a, "agent_id": 4},
        ).status_code
        == 409
    )
    assert store.active(PID) == b
    asyncio.run(odyssey_api.select_thread(hub, PID, "switch", agent_id=2, thread_id=a))
    asyncio.run(send(a, 2, "otra"))
    kw = co.invoke.call_args.kwargs
    assert kw["sid"] == 2 and not kw["worker"] and not kw["allow_write"]
    assert "alpha" in kw["payload"] and "beta" not in kw["payload"]
    assert json.loads(kw["payload"])["agent"]["id"] == 2
    assert [x["id"] for x in c.get("/api/minions/2").json()["threads"]] == [a]
    assert chat_access.snapshot(co)["agent_id"] == 2
    db.init_db(default_cwd=".")
    assert store.thread_agent(PID, a) == 2
    fork = asyncio.run(odyssey_api.select_thread(hub, PID, "fork"))
    assert store.thread_agent(PID, fork) == 2
    assert c.get("/api/minions/6").status_code == 404
    assert (
        c.post(
            "/api/odyssey/thread",
            json={"project_id": PID, "action": "new", "agent_id": 6},
        ).status_code
        == 422
    )


def routine(c, kind="prompt", repeat="weekly"):
    result = c.post(
        "/api/minions/routines",
        json={
            "agent_id": 2,
            "title": "Prueba",
            "kind": kind,
            "repeat": repeat,
            "at": time.time() + 120,
            "prompt": "consulta" if kind == "prompt" else "",
            "zone": "America/Tijuana",
        },
    )
    assert result.is_success, result.text
    with db._conn() as con:
        con.execute(
            "UPDATE minion_routines SET at=? WHERE id=?",
            (time.time() - 60, result.json()["id"]),
        )
    return result.json()


@pytest.mark.parametrize("kind", ["prompt", "reminder"])
def test_delivery_to_inactive_agent_once(lab, kind):
    hub, c = lab
    other = create(c, 4, "otro")
    job = routine(c, kind, "once")

    async def tick():
        await asyncio.gather(routines.tick(hub), routines.tick(hub))
        await routines.tick(hub)

    asyncio.run(tick())
    assert store.active(PID) == other and not db.list_chat_messages(PID)
    (entry,) = db.list_chat_messages(PID, thread_id=job["thread_id"])
    assert entry["slot_id"] == 2
    assert not c.get("/api/minions/4").json()["routines"]
    (r,) = c.get("/api/minions/2").json()["routines"]
    assert not r["enabled"] and r["status"] == "done"
    if kind == "prompt":
        hub.coordinator.invoke.assert_awaited_once()
        kw = hub.coordinator.invoke.call_args.kwargs
        assert kw["sid"] == 2 and not kw["allow_write"] and not kw["worker"]
        assert "history" not in json.loads(kw["payload"])
        assert entry["content"] == "Listo"
    else:
        hub.coordinator.invoke.assert_not_called()
        assert entry["content"] == "Recordatorio · Prueba"


def test_pause_and_failure_without_substitution(lab):
    hub, c = lab
    job = routine(c)

    def action(sid, op):
        return c.post(
            "/api/minions/routines/change",
            json={"agent_id": sid, "id": job["id"], "action": op},
        )

    assert action(4, "delete").status_code == 404
    assert action(2, "pause").is_success
    assert not routines.claim(time.time())
    assert action(2, "resume").is_success
    assert not routines.claim(time.time())
    with db._conn() as con:
        con.execute("UPDATE minion_routines SET at=?", (time.time() - 100,))
    hub.coordinator.roster.return_value = {4: "B"}
    asyncio.run(routines.tick(hub))
    hub.coordinator.invoke.assert_not_called()
    (r,) = c.get("/api/minions/2").json()["routines"]
    assert r["status"] == "error" and r["at"] > time.time()
    assert action(2, "delete").is_success
    assert len(db.list_chat_messages(PID, thread_id=job["thread_id"])) == 1


def test_dst_and_downtime():
    tz = ZoneInfo("America/Tijuana")
    start = datetime(2026, 3, 7, 9, 0, tzinfo=tz)
    after = routines.next_time(
        start.timestamp(), "daily", tz.key, start.timestamp() + 3600
    )
    assert datetime.fromtimestamp(after, tz) == datetime(2026, 3, 8, 9, 0, tzinfo=tz)
    now = after + 12 * 86400
    assert (
        now
        < routines.next_time(start.timestamp(), "weekly", tz.key, now)
        <= now + 7 * 86400
    )
