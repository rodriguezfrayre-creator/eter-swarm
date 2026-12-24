"""Fairy collaboration, Studio permissions and persistent FTS memory."""
import asyncio
import io
import json
import sqlite3
from unittest.mock import AsyncMock, Mock

import pytest

import fairy_memory
import ollama_ops
import server


@pytest.fixture(autouse=True)
def isolated_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(fairy_memory, "DB_PATH", tmp_path / "config" / "fairy_memory.db")


@pytest.mark.parametrize("allow_write", [True, False, None])
def test_chat_permissions_reach_leader_only(tmp_path, monkeypatch, allow_write):
    fake_hub = server.SwarmHub()
    project = {"id": "origin", "cwd": str(tmp_path)}
    monkeypatch.setattr(fake_hub, "active_project", lambda: project)
    monkeypatch.setattr(fake_hub, "dispatch_slot", AsyncMock())
    monkeypatch.setattr(fake_hub.coordinator, "submit", AsyncMock())
    monkeypatch.setattr(server, "hub", fake_hub)
    kwargs = {} if allow_write is None else {"allow_write": allow_write}
    asyncio.run(server.api_chat_send(server.ChatReq(project_id="origin", message="Corrige el bug", **kwargs)))
    fake_hub.dispatch_slot.assert_not_awaited()
    proj, req = fake_hub.coordinator.submit.await_args.args
    assert proj == project
    assert req.allow_write is bool(allow_write)


def make_hub():
    hub = server.SwarmHub.__new__(server.SwarmHub)
    hub.config = {"slots": [
        {"id": sid, "name": name, "handle": f"custom{sid}",
         "provider": "opencode" if sid == 7 else "codex"}
        for sid, name in ((1, "Astra Prime"), (2, "Hoshimi UI"), (3, "Silver Core"),
                          (4, "Stelle QA"), (5, "Bangboo Ops"), (7, "OpenCode"))
    ]}
    hub.runtimes = {s["id"]: server.SlotRuntime(slot_id=s["id"], auth={})
                    for s in hub.config["slots"]}

    async def dispatch(**kwargs):
        rt = hub.runtimes[kwargs["slot_id"]]
        rt.done_event = asyncio.Event()
        rt.last_message = "Hallazgo verificado. " * 200
        # The callback must actually wait for completion, not read an early answer.
        asyncio.get_running_loop().call_soon(rt.done_event.set)

    hub.dispatch_slot = AsyncMock(side_effect=dispatch)
    return hub


@pytest.mark.parametrize("unit,sid", [
    ("astra", 1), ("@hoshimi", 2), ("silver", 3), ("stelle", 4),
    ("bangboo", 5), ("opencode", 7), ("@custom2", 2), ("Astra Prime", 1),
    *[(str(n), n) for n in (1, 2, 3, 4, 5, 7)],
])
def test_consult_routes_read_only_to_origin_project(unit, sid, monkeypatch):
    hub = make_hub()
    monkeypatch.setattr(server, "is_recipe_worker_busy", lambda: False)
    result = asyncio.run(hub.consult_specialist(unit, "Revisa el error", "/tmp/origin", "origin"))
    assert len(result) == 2500
    args = hub.dispatch_slot.call_args.kwargs
    assert args["slot_id"] == sid and args["sandbox"] == "read-only"
    assert args["project_id"] == "origin" and args["cwd"] == "/tmp/origin"
    assert args["allow_failover"] is False and args["resume"] is False


@pytest.mark.parametrize("unit", ["fairy", "6", "@Fairy", "unknown", "0"])
def test_consult_rejects_recursion_and_unknown_units(unit):
    hub = make_hub()
    assert asyncio.run(hub.consult_specialist(unit, "Pregunta", "/tmp", "origin")).startswith("Error")
    hub.dispatch_slot.assert_not_called()


def test_consult_respects_busy_recipe_lock_and_custom_fairy_alias(monkeypatch):
    hub = make_hub()
    hub.runtimes[1].status = "running"
    assert "ocupado" in asyncio.run(hub.consult_specialist("1", "Pregunta", "/tmp", "origin"))
    monkeypatch.setattr(server, "is_recipe_worker_busy", lambda: True)
    assert "recetas" in asyncio.run(hub.consult_specialist("7", "Pregunta", "/tmp", "origin"))
    hub.config["slots"].append({"id": 6, "name": "Fairy Local", "handle": "local"})
    assert "recursión" in asyncio.run(hub.consult_specialist("local", "Pregunta", "/tmp", "origin"))
    hub.dispatch_slot.assert_not_called()


def test_consult_timeout_is_reported(monkeypatch):
    hub = make_hub()
    monkeypatch.setattr(server, "is_recipe_worker_busy", lambda: False)

    async def timeout(awaitable, timeout):
        awaitable.close()
        assert timeout == 90
        raise TimeoutError

    monkeypatch.setattr(server.asyncio, "wait_for", timeout)
    assert "90 segundos" in asyncio.run(hub.consult_specialist("1", "Pregunta", "/tmp", "origin"))


def test_memory_persists_updates_and_deletes_in_fts5():
    saved = fairy_memory.remember_fact("monitor", "Resolución 1920x1080 y VRR", "hardware")
    assert saved["updated_at"] and saved["category"] == "hardware"
    with sqlite3.connect(fairy_memory.DB_PATH) as conn:
        assert conn.execute("SELECT content FROM facts WHERE key='monitor'").fetchone()[0] == saved["content"]
        assert conn.execute("SELECT key FROM facts_fts WHERE facts_fts MATCH 'VRR'").fetchone()[0] == "monitor"
    assert fairy_memory.recall_facts('¿Qué resolución usa mi monitor? " OR *')[0]["key"] == "monitor"
    fairy_memory.remember_fact("monitor", "Frecuencia 200Hz", "pantalla")
    assert fairy_memory.recall_facts("VRR") == []
    assert fairy_memory.recall_facts("200Hz")[0]["category"] == "pantalla"
    assert fairy_memory.forget_fact("monitor") is True
    assert fairy_memory.recall_facts("200Hz") == []
    assert fairy_memory.forget_fact("monitor") is False


def test_memory_tools_work_without_project_and_obey_limits():
    for index in range(7):
        result = ollama_ops.execute_fairy_tool("remember_fact", {
            "key": f"dato{index}", "content": "Preferencia ciruela", "category": "estilo",
        }, "")
        assert json.loads(result)["key"] == f"dato{index}"
    hits = json.loads(ollama_ops.execute_fairy_tool("recall_facts", {"query": "ciruela", "limit": 2}, ""))
    assert len(hits) == 2
    assert json.loads(ollama_ops.execute_fairy_tool("forget_fact", {"key": "dato0"}, ""))["forgotten"]
    assert fairy_memory.recall_facts("ciruela", limit=0) == []
    assert fairy_memory.recall_facts('" * : ()') == []
    assert ollama_ops.execute_fairy_tool("remember_fact", {}, "").startswith("Error")


def fake_ollama(monkeypatch, replies):
    requests = []
    responses = iter(replies)

    def urlopen(req, **kwargs):
        requests.append(json.loads(req.data))
        reply = next(responses)
        if isinstance(reply, list):
            return io.BytesIO(b"\n".join(json.dumps(r).encode() for r in reply))
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(ollama_ops.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(ollama_ops, "load_fairy_tools", lambda: None)
    return requests


def test_runner_limits_consultations_and_streams_synthesis(monkeypatch):
    tc = lambda unit: {"function": {"name": "consult_specialist", "arguments": {"unit": unit, "question": "Revisa"}}}
    requests = fake_ollama(monkeypatch, [
        {"message": {"tool_calls": [tc("fairy"), tc("astra"), tc("silver")]}},
        {"message": {"content": "Un borrador sin razonamiento"}},
        [{"message": {"content": "Master, este es mi análisis."}, "done": True}],
    ])
    consult = Mock(return_value="Evidencia del especialista")
    output = list(ollama_ops.stream_ollama_chat(
        "fairy", "Consulta el problema", enable_tools=True, effort="low", specialist_consult_fn=consult,
    ))
    consult.assert_called_once_with("astra", "Revisa")
    assert requests[-1]["stream"] is True and requests[-1]["think"] is False
    tools = [m["content"] for m in requests[-1]["messages"] if m["role"] == "tool"]
    assert "recursión" in tools[0] and "Evidencia" in tools[1] and "máximo" in tools[2]
    assert "Master" in output[0][0]


def test_runner_allows_two_consultations_across_rounds(monkeypatch):
    reply = {"message": {"tool_calls": [{"function": {
        "name": "consult_specialist", "arguments": {"unit": "1", "question": "Pregunta"},
    }}]}}
    requests = fake_ollama(monkeypatch, [reply, reply, reply, [{"done": True}]])
    consult = Mock(return_value="Resultado")
    list(ollama_ops.stream_ollama_chat("fairy", "Pregunta a Astra", enable_tools=True, specialist_consult_fn=consult))
    assert consult.call_count == 2
    assert "máximo" in requests[-1]["messages"][-1]["content"]


def test_runner_injects_only_three_bounded_relevant_memories(monkeypatch):
    for i in range(5):
        fairy_memory.remember_fact(f"vrr{i}", "VRR " + "x" * 1000)
    fairy_memory.remember_fact("unrelated", "Recetas de cocina")
    requests = fake_ollama(monkeypatch, [[{"done": True}]])
    list(ollama_ops.stream_ollama_chat("fairy", "VRR"))
    system = requests[0]["messages"][0]["content"]
    assert system.count('"key": "vrr') == 3
    assert "unrelated" not in system
    assert len(system) < 2300


def test_read_only_opencode_receives_restricted_permissions(monkeypatch, tmp_path):
    hub = make_hub()
    hub.broadcast = AsyncMock()
    hub.snapshot = dict
    monkeypatch.setattr(server.opencode_ops, "build_opencode_cmd", lambda **kw: ["opencode"])
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", '{"model":"existing"}')
    observed = {}

    async def launch(*args, **kwargs):
        observed.update(kwargs)
        raise RuntimeError("Stop before launching a real process")

    monkeypatch.setattr(server.asyncio, "create_subprocess_exec", launch)
    monkeypatch.setattr(server.db, "save_run", lambda *args, **kw: None)
    monkeypatch.setattr(server, "send_desktop_notify", lambda *args: None)
    asyncio.run(hub._run_opencode(hub.runtimes[7], {"code": "UNIT-07", "name": "OpenCode"},
                                  "Inspect", tmp_path, "test", [], None, "origin", "read-only"))
    config = json.loads(observed["env"]["OPENCODE_CONFIG_CONTENT"])
    assert config["model"] == "existing"
    assert config["permission"]["*"] == "deny" and config["permission"]["read"] == "allow"
