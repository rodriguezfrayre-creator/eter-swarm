import asyncio
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

import db
import fairy_rounds as fr
import server


@pytest.fixture
def r(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path/"swarm.db")
    db.init_db()
    project = {"id":fr.PROJECT,"cwd":str(tmp_path)}
    units = {4:NS(status="idle",mission_id=None),5:NS(status="idle",mission_id=None)}
    async def launch(**kw):
        unit = units[kw["slot_id"]]
        unit.status, unit.mission_id = "running", kw["mission_id"]
        db.update_kanban_fields(kw["kanban_id"], run_id="a", column_name="running",slot_id=kw["slot_id"])
        return {"run_id":"a"}
    hub = NS(config={},active_project=lambda:project,runtimes=units,dispatch_slot=AsyncMock(side_effect=launch),
             broadcast=AsyncMock(), snapshot=dict)
    roster = [{"slot": 4,"name": "Stelle","primary": 80,"weekly": 70,"reason": "","estimated": False}]
    ctrl = NS(hub=hub,root=tmp_path,lock=asyncio.Lock(),busy=lambda:False,store=NS(pending=list),
              refresh=AsyncMock(),roster=Mock(return_value=roster))
    obj = fr.Rounds(ctrl,tmp_path)
    monkeypatch.setattr(fr.ollama_ops,"is_game_mode_active",lambda:False)
    monkeypatch.setattr(fr.ollama_ops,"OLLAMA_URL","http://127.0.0.1:11434")
    monkeypatch.setattr(fr.ollama_ops,"_http_json",Mock(return_value={"message":{"content":
        json.dumps({"agente": "Stelle","criterio": "prueba","voz": "Quiero ver el borde de ese minuto."})}}))
    obj.start()
    asyncio.run(obj.command("/rondas activar"))
    return obj


def send(r, text="comprueba el minuto"):
    asyncio.run(r.command("/ronda "+text))
    return db.list_kanban(fr.PROJECT)[-1]["id"]


def chat():
    return '\n'.join(m['content'] for m in db.list_chat_messages(fr.PROJECT))


def test_no_job_means_no_cost(r):
    asyncio.run(r.tick())
    r.ctrl.refresh.assert_not_awaited()
    fr.ollama_ops._http_json.assert_not_called()
    assert not r.hub.dispatch_slot.called


def test_full_round_no_replay_and_chat(r):
    key=send(r)
    assert send(r)==key
    async def two():
        await asyncio.gather(r.tick(),r.tick())
    asyncio.run(two())
    assert r.ctrl.refresh.await_count==2
    assert all(c.kwargs['force'] for c in r.ctrl.refresh.await_args_list)
    kw=r.hub.dispatch_slot.await_args.kwargs
    assert kw["sandbox"]=="read-only" and kw["effort"]=="low" and not kw["allow_failover"]
    assert "80%/70%" in chat() and "Quiero ver" in chat()
    assert "Quiero ver" not in kw["prompt"]
    with db._conn() as con:
        con.execute("INSERT INTO runs(run_id,project_id,mission_id,slot_id,status,last_message,model,output_tokens) VALUES ('a',?,?,4,'done','respuesta de prueba','sol',9)",(fr.PROJECT,kw["mission_id"]))
    r.hub.runtimes[4].status="done"
    db.finish_kanban_run(key,"a","done")
    restarted=fr.Rounds(r.ctrl,r.workspace)
    restarted.start()
    for _ in range(2):
        asyncio.run(restarted.tick())
    assert chat().count("respuesta de prueba")==1
    assert db.list_kanban(fr.PROJECT)[0]["column_name"]=="review"
    assert restarted.enabled and r.hub.dispatch_slot.await_count==1


@pytest.mark.parametrize("primary,weekly,reason",[(0,90,""),(90,9,""),(None,None,"sin verificar"),
                                                  (90,99,"reservado"),(29,90,"")])
def test_no_budget_no_plan(r,primary,weekly,reason):
    send(r)
    r.ctrl.roster()[0].update(primary=primary,weekly=weekly,reason=reason)
    asyncio.run(r.tick())
    fr.ollama_ops._http_json.assert_not_called()
    r.hub.dispatch_slot.assert_not_awaited()


def test_quota_drop_while_planning(r):
    send(r)
    low=dict(r.ctrl.roster()[0],primary=1)
    r.ctrl.roster.side_effect=[r.ctrl.roster(),[low]]
    asyncio.run(r.tick())
    assert "cambió" in chat()
    r.hub.dispatch_slot.assert_not_awaited()


def test_pause_persists_and_changed_project_stops(r):
    send(r)
    asyncio.run(r.command("/rondas pausar"))
    r.start()
    assert not r.enabled
    asyncio.run(r.tick())
    asyncio.run(r.command("/rondas activar"))
    def switch(*a):
        r.hub.active_project()["id"]="other"
        return 4,"criterio","hola"
    with pytest.MonkeyPatch.context() as m:
        m.setattr(fr,"plan",switch)
        asyncio.run(r.tick())
    r.hub.dispatch_slot.assert_not_awaited()


def test_never_forge_completion_or_retry_after_restart(r):
    send(r)
    asyncio.run(r.tick())
    r.hub.runtimes[4].status="idle"
    db.recover_interrupted()
    r.start()
    asyncio.run(r.tick())
    assert "Verificando ejecución" == r.status
    with db._conn() as con:
        con.execute("UPDATE fairy_round_tasks SET started=started-61")
    asyncio.run(r.tick())
    asyncio.run(r.tick())
    assert r.hub.dispatch_slot.await_count==1
    assert "sin reenvío" in chat()


def test_dependency_and_hourly_cap(r):
    key=send(r)
    db.update_kanban_fields(key,depends_on="missing")
    asyncio.run(r.tick())
    assert "aprobada" in chat()
    db.update_kanban_fields(key,depends_on="")
    with db._conn() as con:
        con.executemany("INSERT INTO fairy_round_tasks(card, started, closed) VALUES (?, ?,1)",
                        [(str(i),fr.time.time()) for i in range(3)])
    asyncio.run(r.tick())
    assert "tres tareas" in chat()
    r.ctrl.refresh.assert_not_awaited()


def test_no_arbitrary_path_or_silent_write(r):
    with pytest.raises(HTTPException):
        send(r,"editar prueba")
    asyncio.run(r.command("/ronda editar prueba",True))
    key=db.list_kanban(fr.PROJECT)[0]['id']
    db.update_kanban_fields(key,prompt="otra tarea")
    asyncio.run(r.tick())
    r.hub.dispatch_slot.assert_not_awaited()
    db.update_kanban_fields(key,prompt="prueba",cwd="/tmp")
    r.after=0
    asyncio.run(r.tick())
    r.hub.dispatch_slot.assert_not_awaited()
    db.update_kanban_fields(key,cwd=str(r.workspace))
    r.after=0
    asyncio.run(r.tick())
    assert r.hub.dispatch_slot.await_args.kwargs["sandbox"]=="workspace-write"


def test_style_only_local_and_no_prompt_execution(r):
    (r.workspace/"fairy_character.json").write_text(json.dumps(
        {"adjectives": ["juguetona"],"style": {"all":["voz propia"]},"lore": "privado"}))
    send(r)
    asyncio.run(r.tick())
    local = str(fr.ollama_ops._http_json.call_args)
    assert "juguetona" in local and "privado" not in local
    assert "voz propia" not in r.hub.dispatch_slot.await_args.kwargs["prompt"]


def test_chat_command_never_dispatches_mentions_directly(r,monkeypatch):
    monkeypatch.setattr(server,"hub",r.hub)
    monkeypatch.setattr(server,"rounds",r)
    with pytest.raises(ValueError, match="slots"):
        server.ChatReq(project_id=fr.PROJECT,message="@fairy /ronda consulta @todos", slots=[1,4])
    r.hub.dispatch_slot.assert_not_awaited()
    assert not db.list_kanban(fr.PROJECT)


@pytest.mark.parametrize("voice",["Revisé el archivo y encontré un problema.", "X"*600, ""])
def test_unreliable_model_prose_does_not_stop_or_misrepresent_a_valid_assignment(r, voice):
    send(r)
    fr.ollama_ops._http_json.return_value={"message":{"content":
        json.dumps({"agente": "Stelle","criterio": "prueba","voz": voice})}}
    asyncio.run(r.tick())
    assert r.hub.dispatch_slot.await_count==1
    assert "Quiero ver la prueba" in chat() and "encontré un problema" not in chat()


def test_history_preserves_speaker_and_drops_machine_notices():
    raw = [
        {"role": "user","slot_id": 6,"content": "yo soy el usuario"},
        {"role": "user","slot_id": None,"content": "@fairy /ronda tarea"},
        {"role": "assistant","slot_id": 6,"content": "mensaje automático","cognitive_mode": "Rondas"},
        {"role": "assistant","slot_id": 4,"content": "mi diagnóstico"},
        {"role": "assistant","slot_id": 6,"content": "mi opinión"},
    ]
    history=fr.studio_history(raw)
    assert [x["role"] for x in history]==["user","user","assistant"]
    assert "Stelle" in history[1]["content"] and history[-1]["content"]=="mi opinión"


def test_rotation_prefers_rested_unit_when_possible(r):
    with db._conn() as con:
        con.execute("INSERT INTO fairy_round_tasks(card,started,closed) VALUES ('test',?,1)",(fr.time.time(),))
        con.execute("INSERT INTO runs(run_id,project_id,slot_id,mission_id) VALUES ('run',?,4,'fairy-round-test')",(fr.PROJECT,))
    assert fr.rotate([{"slot":4},{"slot":5}],fr.PROJECT)==[{"slot":5}]
    assert fr.rotate([{"slot":4}],fr.PROJECT)==[{"slot":4}]


def test_two_independent_rounds_start_without_user_input(r):
    send(r,"primera")
    send(r,"segunda")
    asyncio.run(r.tick())
    task=db.list_kanban(fr.PROJECT)[0]
    r.hub.runtimes[4].status="done"
    with db._conn() as con:
        con.execute("INSERT INTO runs(run_id,project_id,mission_id,slot_id,status,last_message) VALUES ('a',?,?,4,'done','resultado')",
                    (fr.PROJECT,'fairy-round-'+task["id"]))
    db.finish_kanban_run(task["id"],"a","done")
    asyncio.run(r.tick())
    assert r.ctrl.refresh.await_count==4
    assert r.hub.dispatch_slot.await_count==2
    assert r.hub.dispatch_slot.await_args.kwargs['prompt'].startswith("segunda")


def test_fairy_is_grounded_in_active_round_settings_without_tool_calls(r, monkeypatch):
    monkeypatch.setattr(server,"rounds",r)
    monkeypatch.setattr(server,"CONFIG_ROOT", r.workspace)
    monkeypatch.setattr(server.db, "list_knowledge_entries",lambda *a,**kw:[])
    monkeypatch.setattr(server.db, "search_library_chunks",lambda *a,**kw:[])
    monkeypatch.setattr(server.db, "save_run",lambda *a:None)
    monkeypatch.setattr(server,"send_desktop_notify", lambda *a:None)
    mirror=Mock(return_value=iter([("listo",None)]))
    monkeypatch.setattr(server.ollama_ops,"stream_ollama_chat",mirror)
    rt=server.SlotRuntime(slot_id=6,auth={})
    asyncio.run(server.SwarmHub._run_ollama(r.hub, rt, {"code":"UNIT-06"}, "Solo conversación",
        r.workspace,fr.MODEL,fr.PROJECT,web_mode="off",auto_learn=False))
    assert mirror.called,(rt.status,list(rt.events)[-2:])
    assert not mirror.call_args.kwargs["enable_tools"]
    assert "Automatización activa" in mirror.call_args.kwargs["system_prompt"]
