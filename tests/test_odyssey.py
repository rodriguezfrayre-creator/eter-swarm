import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import db
import hierarchy
import hierarchy_provider
import odyssey_api as api
import odyssey_store as store
import odyssey_web as web
import server


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "sample.db")
    db.init_db(default_cwd=str(tmp_path))
    project = db.get_project(db.DEFAULT_PROJECT_ID)
    project["inject_context"] = False
    hub = SimpleNamespace(
        clients={},
        active_project=lambda: project,
        previews=SimpleNamespace(status_all=dict),
    )
    hub.coordinator = hierarchy.Coordinator(
        hub,
        AsyncMock(return_value={5: "Bangboo"}),
        AsyncMock(return_value="Consulta lista"),
    )
    app = FastAPI()
    api.register(app, hub)
    return hub, project, TestClient(app)


def test_switch_preserves_completed_plan_never_grants_execution(workspace):
    hub, project, client = workspace
    pid = project["id"]
    db.add_chat_message(
        {"id": "a", "project_id": pid, "role": "user", "content": "Hola", "cognitive_mode": "HITL"}
    )
    flow = hierarchy.new_flow()
    flow.update(
        state="COMPLETED", approved=["old", 1], plan={"tasks": [{"output": "private"}]}
    )
    db.save_flow(pid, flow)
    hub.coordinator.flows[pid] = flow

    def change(**data):
        return client.post("/api/odyssey/thread", json={"project_id": pid, **data})

    assert change(action="fork", title="Otra").is_success
    rows = db.list_chat_messages(pid)
    assert rows[0]["id"] != "a" and rows[0]["cognitive_mode"] == "HITL"
    assert hub.coordinator.view(pid)["state"] == "IDLE"
    db.clear_chat_messages(pid)
    assert db.list_chat_messages(pid) == []
    assert change(action="switch", thread_id="main").is_success
    assert db.list_chat_messages(pid)[0]["id"] == "a"
    assert db.read_flow(pid)["approved"] is None
    assert db.read_flow(pid)["plan"]["tasks"][0]["output"] is None
    hub.coordinator.flows[pid].update(state="WAITING_APPROVAL")
    assert change(action="new", title="Otra").status_code == 409


def test_chat_only_invokes_one_leader_and_rejects_grants(workspace):
    hub, project, _ = workspace
    pid = project["id"]
    store.add(pid, "memory", "Editor", "Prefiero Vim")
    store.add("different", "memory", "Editor", "otra cuenta")

    async def run():
        req = server.ChatReq(
            project_id=pid, mode="chat", message="¿Qué editor prefiero?"
        )
        await hub.coordinator.submit(project, req)
        await hub.coordinator.jobs[pid]
        assert hub.coordinator.view(pid)["state"] == "IDLE"
        assert db.list_chat_messages(pid)[-1]["content"] == "Consulta lista"
        for key in ("allow_write", "allow_network"):
            with pytest.raises(server.HTTPException):
                await hub.coordinator.submit(
                    project, req.model_copy(update={key: True})
                )

    asyncio.run(run())
    call = hub.coordinator.invoke.call_args.kwargs
    hub.coordinator.invoke.assert_awaited_once()
    assert call["sid"] == 5 and not call["worker"] and not call["allow_write"]
    data = json.loads(call["payload"])
    assert "Vim" in data["memory"] and "otra cuenta" not in data["memory"]


def test_scheduled_reports_and_recurring_reminders_are_non_executing(workspace):
    hub, project, client = workspace
    pid = project["id"]
    store.schedule(pid, "Resumen", "status", time.time() - 31, "once")
    store.schedule(pid, "Pendiente", "reminder", time.time() - 10, "weekly")
    asyncio.run(api.tick(hub))
    asyncio.run(api.tick(hub))
    assert len(store.schedules(pid)) == 1
    assert len(store.items(pid)) == 1
    assert len(db.list_chat_messages(pid)) == 2
    hub.coordinator.invoke.assert_not_called()
    assert client.get("/api/odyssey/overview?project_id=other").status_code == 409
    assert (
        client.post(
            "/api/odyssey/schedule",
            json={
                "project_id": pid, "title": "x", "kind": "command", "at": 2000000000, "repeat": "once"
            },
        ).status_code
        == 422
    )


def test_research_keeps_sources_and_library_can_edit(workspace, monkeypatch):
    _hub, project, client = workspace
    pid = project["id"]
    monkeypatch.setattr(
        web,
        "gather",
        AsyncMock(
            return_value=[
                {
                    "url": "https://example.org",
                    "title": "A",
                    "text": "Referencia",
                    "type": "página",
                }
            ]
        ),
    )
    data = client.post(
        "/api/odyssey/research", json={"project_id": pid, "query": "Tema"}
    ).json()
    assert "https://example.org" in data["body"]
    assert store.items(pid)[0]["kind"] == "report"
    assert client.post(
        "/api/odyssey/item",
        json={
            "project_id": pid, "id": data["id"], "kind": "report", "title": "Revisión", "body": "Nuevo"
        },
    ).is_success
    assert [i["body"] for i in store.items(pid)] == ["Nuevo"]


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org",
        "https://127.0.0.1",
        "https://[::1]/",
        "https://169.254.169.254",
        "https://user:pw@example.org",
        "https://example.org:8443",
        "https://[::ffff:127.0.0.1]",
    ],
)
def test_limited_browser(url):
    with pytest.raises(ValueError):
        web.address(url)


def test_opencode_terminal_requires_write(tmp_path):
    assert "mcp" not in hierarchy_provider.oc_config(tmp_path, False, False)
    assert "mcp" not in hierarchy_provider.oc_config(tmp_path, False, True)
    if Path("/usr/bin/bwrap").is_file():
        for network, flag in [(False, "none"), (True, "network")]:
            cfg = hierarchy_provider.oc_config(tmp_path, True, network)
            assert cfg["permission"]["external_directory"] == "deny"
            assert cfg["mcp"]["workspace"]["command"][-2:] == [str(tmp_path), flag]


def test_research_refines_unrelated_hits(monkeypatch):
    monkeypatch.setattr(
        web,
        "search",
        lambda q: [{"url": "https://example.org", "title": "Weather", "snippet": "Rain"}],
    )
    monkeypatch.setattr(
        web,
        "supplement",
        lambda q, t: [
            {"url": "https://example.net", "title": "Asyncio Tasks", "snippet": "Asyncio"}
        ],
    )

    def read(url):
        assert url == "https://example.net"
        return {
            "url": url,
            "title": "Asyncio",
            "text": "Navigation " * 400 + "Asyncio tasks and loops.",
        }

    monkeypatch.setattr(web, "read_page", read)
    rows = asyncio.run(web.gather("Asyncio tasks"))
    assert len(rows) == 1 and "Asyncio tasks" in rows[0]["text"]


def test_chat_details_and_cursor_are_scoped_to_the_requested_thread(workspace):
    _hub, project, client = workspace
    pid = project["id"]
    for i in range(83):
        db.add_chat_message({"id": f"old-{i}", "project_id": pid, "role": "leader", "content": str(i), "created_at": 10})
    current = store.create(pid, "Nuevo")
    db.add_chat_message({"id": "current", "project_id": pid, "role": "user", "content": "Otro hilo"})
    endpoint = "/api/odyssey/thread"
    query = {"project_id": pid, "thread_id": "main"}
    newest = client.get(endpoint, params=query).json()
    assert newest["has_more"] and len(newest["messages"]) == 80
    assert newest["messages"][0]["id"] == "old-3"
    first = client.get(endpoint, params=dict(query, before="old-3")).json()
    assert not first["has_more"]
    assert [message["id"] for message in first["messages"]] == ["old-0", "old-1", "old-2"]
    assert client.get(endpoint, params=dict(query, before="current")).status_code == 404
    assert client.get(endpoint, params=dict(query, project_id="other")).status_code == 409
    assert client.get(endpoint, params=dict(query, thread_id="unknown")).status_code == 404
    assert store.active(pid) == current


def test_inflight_reply_keeps_its_conversation_when_project_changes(workspace, monkeypatch):
    hub, project, _ = workspace
    pid = project["id"]
    other = db.upsert_project({"id": "another", "name": "Otro", "cwd": project["cwd"]})
    first = store.create(pid, "Origen")
    second = store.create(other["id"], "Destino")

    async def run():
        started, finish = asyncio.Event(), asyncio.Event()

        async def invoke(**kwargs):
            started.set()
            await finish.wait()
            return "Respuesta en origen"

        hub.coordinator.invoke = invoke
        req = server.ChatReq(project_id=pid, thread_id=first, mode="chat", message="Pregunta")
        await hub.coordinator.submit(project, req)
        await started.wait()
        with pytest.raises(server.HTTPException) as exc:
            await api.select_thread(hub, pid, "new")
        assert exc.value.status_code == 409
        hub.active_project = lambda: other
        finish.set()
        await hub.coordinator.jobs[pid]
        assert [m["content"] for m in db.list_chat_messages(pid, thread_id=first)] == [
            "Pregunta", "Respuesta en origen",
        ]
        assert db.list_chat_messages(other["id"], thread_id=second) == []
        hub.active_project = lambda: project
        monkeypatch.setattr(server, "hub", hub)
        archived = await server.api_chat_clear(project_id=pid, thread_id=first)
        assert archived["active"] != first
        assert db.list_chat_messages(pid) == []
        db.add_chat_message({"id": "new-only", "project_id": pid, "role": "leader", "content": "Otro contexto"})
        store.init()
        assert store.active(pid) == archived["active"]
        await api.select_thread(hub, pid, "switch", thread_id=first)
        assert len(db.list_chat_messages(pid)) == 2
        hub.coordinator.invoke = AsyncMock(return_value="Continuación")
        await hub.coordinator.submit(project, req.model_copy(update={"message": "Continúa"}))
        await hub.coordinator.jobs[pid]
        payload = json.loads(hub.coordinator.invoke.call_args.kwargs["payload"])
        assert [item["text"] for item in payload["history"]] == ["Pregunta", "Respuesta en origen"]
        assert db.list_chat_messages(pid)[-1]["content"] == "Continuación"

    asyncio.run(run())


def test_general_chat_separate_history_web_and_agent(workspace, monkeypatch):
    import chat_access as access
    hub, project, client = workspace
    pid = access.GENERAL
    store.add(project["id"], "memory", "Editor", "Dato privado")
    web_pages = AsyncMock(return_value=[
        {"title": "Ejemplo", "url": "https://example.com", "text": "Página pública", "type": "page"}
    ])
    monkeypatch.setattr(web, "gather", web_pages)
    monkeypatch.setattr(server, "hub", hub)

    async def run():
        req = server.ChatReq(mode="chat", message="/web ejemplo", agent_id=5)
        await server.api_chat_send(req)
        await hub.coordinator.jobs[pid]
        for field in ("allow_write", "allow_network", "allow_admin"):
            with pytest.raises(server.HTTPException):
                await server.api_chat_send(req.model_copy(update={field: True}))
        with pytest.raises(server.HTTPException) as error:
            await server.api_chat_send(req.model_copy(update={"agent_id": 2}))
        assert error.value.status_code == 409

    asyncio.run(run())
    web_pages.assert_awaited_once_with("ejemplo")
    hub.coordinator.invoke.assert_awaited_once()
    call = hub.coordinator.invoke.call_args.kwargs
    assert call["web_chat"] and not call["worker"] and not call["allow_write"]
    data = json.loads(call["payload"])
    assert not data.keys() & {"project", "memory", "context", "skills"}
    assert data["history"] == [] and data["web_pages"][0]["text"] == "Página pública"
    assert db.get_project(pid) is None and not db.list_chat_messages(project["id"])
    state = access.snapshot(hub.coordinator)
    assert len(state["chat_messages"]) == 2
    assert state["chat_messages"][-1]["slot_id"] == 5
    assert state["orchestration"]["last_responder"] == 5
    assert client.post("/api/odyssey/thread",json={"project_id": pid,"action": "new", "title": "Otro"}).is_success
    assert not access.snapshot(hub.coordinator)["chat_messages"]
    assert client.post("/api/odyssey/thread",json={"project_id": pid,"action": "switch", "thread_id": "main"}).is_success
    assert len(access.snapshot(hub.coordinator)["chat_messages"]) == 2


def test_claude_session_only_and_streamed_image(monkeypatch):
    import chat_access as access
    monkeypatch.setenv("ANTHROPIC_API_KEY", "unused")
    assert "ANTHROPIC_API_KEY" not in access._env()
    monkeypatch.setattr(access, "CLAUDE_BIN", "/bin/true")
    mock = AsyncMock(side_effect=[
        (0, b'{"loggedIn":true,"authMethod":"api_key"}'),
        (0, b'{"loggedIn":true,"authMethod":"claude.ai"}'),
        (0, b'{"type":"assistant"}\n{"type":"result","result":"azul"}\n'),
    ])
    monkeypatch.setattr(access, "_run", mock)
    assert not asyncio.run(access.claude_status())["connected"]
    kwargs = {"system": "Consulta", "payload": "Color", "worker": False, "allow_write": False,
                  "web_chat": True, "planning_images": [{"content": b"img"}]}
    assert asyncio.run(access.claude_turn(**kwargs)) == "azul"
    args = mock.call_args.args[0]
    assert args[args.index("--output-format")+1] == "stream-json"
    assert args[args.index("--tools")+1] == "WebSearch"
    with pytest.raises(RuntimeError):
        asyncio.run(access.claude_turn(**{**kwargs, "worker": True}))


def test_chat_model_and_effort_are_scoped_to_explicit_agent(workspace):
    import chat_access as access
    hub, _, _ = workspace
    hub.model_options = lambda sid: [
        {"slug": "demo", "default_effort": "low", "efforts": ["low", "high"]}
    ]
    request = server.ChatReq(
        mode="chat", message="hola", agent_id=5, chat_model="demo", chat_effort="high"
    )

    async def run():
        for bad in ({"agent_id": None}, {"chat_model": "otro"}, {"chat_effort": "max"},
                    {"chat_model": None}, {"plan_id": "pendiente"}):
            with pytest.raises(server.HTTPException) as exc:
                await hub.coordinator.submit(access.scope(), request.model_copy(update=bad))
            assert exc.value.status_code == 422
        assert not db.list_chat_messages(access.GENERAL)
        await hub.coordinator.submit(access.scope(), request)
        await hub.coordinator.jobs[access.GENERAL]
        assert hub.coordinator.invoke.call_args.kwargs["leader_options"] == {
            "model": "demo", "effort": "high"
        }
        auto = request.model_copy(update={"chat_model": None, "chat_effort": None})
        await hub.coordinator.submit(access.scope(), auto)
        await hub.coordinator.jobs[access.GENERAL]
        assert "leader_options" not in hub.coordinator.invoke.call_args.kwargs

    asyncio.run(run())


def test_claude_model_flags(monkeypatch):
    import chat_access as access
    run = AsyncMock(return_value=(0,b'{"result":"ok"}'))
    monkeypatch.setattr(access, "_run", run)
    monkeypatch.setattr(access, "claude_status", AsyncMock(return_value={"connected": True}))
    result = asyncio.run(access.claude_turn(
        system="test", payload="hola", worker=False, allow_write=False,
        leader_options={"model":"sonnet","effort":"low"},
    ))
    args = run.call_args.args[0]
    assert result == "ok"
    assert args[args.index("--model") + 1] == "sonnet"
    assert args[args.index("--effort") + 1] == "low"


def test_mission_model_only_reaches_leader(workspace):
    hub, _, _ = workspace
    flow = hierarchy.new_flow()
    flow["leader_options"] = {"model":"demo","effort":"medium"}
    async def run():
        for sid, worker in [(1, False), (4, False), (5, True)]:
            await hub.coordinator.turn(flow, sid, "reglas", {}, worker=worker)
            assert ("leader_options" in hub.coordinator.invoke.call_args.kwargs) == (sid == 1)
    asyncio.run(run())


def test_opencode_empty_catalog_filters_secondary_metadata(monkeypatch, tmp_path):
    import chat_access as access
    binary = tmp_path / ".opencode/bin/opencode"
    binary.parent.mkdir(parents=True)
    binary.touch()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(access.opencode_ops, "OPENCODE_BIN", "/usr/bin/opencode")
    monkeypatch.setattr(access.opencode_ops, "cached_opencode_models", lambda: [{"slug":"go"}])
    allowed = {"slug":"go","efforts":["high"]}
    mock = AsyncMock(side_effect=[[], [allowed, {"slug":"not-in-plan"}]])
    monkeypatch.setattr(access, "_opencode_details", mock)
    assert asyncio.run(access._provider_models(7)) == [allowed]
    assert mock.await_count == 2
