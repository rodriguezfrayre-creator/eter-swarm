"""Exercise the real controller against a deterministic provider and a temporary SQLite DB."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

import db
import hierarchy
import server
from hierarchy_contracts import CRITIC, LEADER, WORKER, Plan, parse


def task(key, role, *deps):
    return {"task_id": key, "role": role, "instruction": f"Paso {key}", "dependencies": list(deps),
                "status": "pending", "output": None}


def answer(status="DONE", value="out"):
    return json.dumps({"status": status, "summary": "breve", "output": value, "error_detail": None})


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "project.db")
    db.init_db()
    project = db.upsert_project({"id": "test", "name": "Test", "cwd": str(tmp_path), "inject_context": False})
    hub = SimpleNamespace(clients={}, active_project=lambda: project, broadcast=AsyncMock())
    e = SimpleNamespace(project=project, hub=hub, calls=[], reviews=[], events=[],
                        tasks=[task("a", "A"), task("b", "B"), task("c", "A", "a", "b")])

    async def broadcast(data):
        e.events.append(data["event"])

    async def invoke(**args):
        e.calls.append(args)
        data = json.loads(args["payload"])
        if args["worker"]:
            if hasattr(e, "worker"):
                return await e.worker(args)
            return answer(value="out " + data["instruction"])
        assert not args["allow_write"]
        if args["system"].startswith(CRITIC):
            return e.reviews.pop(0) if e.reviews else "APROBADO_SIN_CAMBIOS"
        assert args["system"].startswith(LEADER)
        if data["phase"] == "COMPLETED":
            e.results = data["results"]
            return "Síntesis final"
        return json.dumps({"plan_id": data["plan_id"], "objective": "Objetivo", "tasks": e.tasks})

    hub.broadcast.side_effect = broadcast
    e.roster = AsyncMock(side_effect=lambda: {1:"Astra", 2:"B", 3:"C", 4:"QA", 5:"A"})
    e.engine = hierarchy.Coordinator(hub, e.roster, invoke)
    e.invoke = invoke
    return e


async def submit(e, text="Idea privada @todos", wait=True, **params):
    req = server.ChatReq(project_id="test", message=text, **params)
    await e.engine.submit(e.project, req)
    if wait:
        await e.engine.jobs["test"]
    return e.engine.view("test")


def version(s):
    return {"plan_id": s["plan"]["plan_id"], "revision": s["revision"]}


@pytest.mark.parametrize("write,worker_role,blocked", [
    (True, "QA · solo lectura", True),
    (False, "QA · solo lectura", False),
    (True, "QA · lectura y escritura", False),
])
def test_execution_capability_is_checked_before_any_provider_turn(env, write, worker_role, blocked):
    async def run():
        # The writable leader is excluded from the Worker execution catalogue.
        env.roster.side_effect = lambda: {1: "Líder con escritura", 4: worker_role}
        env.tasks = [task("a", worker_role)]
        state = await submit(env, allow_write=write)
        if blocked:
            assert "Worker con escritura" in state["error"]
            assert env.calls == []  # no draft, review, repair or Worker call
        else:
            assert state["state"] == "WAITING_APPROVAL" and not state["error"]
            assert env.calls and not any(c["worker"] for c in env.calls)
    asyncio.run(run())


def test_writable_reviewer_remains_usable_when_other_worker_is_read_only(env):
    async def run():
        env.roster.side_effect = lambda: {1: "Líder", 4: "QA con escritura", 5: "Auxiliar · solo lectura"}
        env.tasks = [task("a", "QA con escritura")]
        state = await submit(env, allow_write=True)
        assert state["state"] == "WAITING_APPROVAL" and not state["error"]
        assert state["plan"]["tasks"][0]["role"] == "QA con escritura"
        assert not any(c["worker"] for c in env.calls)
    asyncio.run(run())


@pytest.mark.parametrize("observations,count", [([],1), (["MEJORA quitar ruido"],2),
                                               (["CRÍTICO 1", "MEJORA 2", "MEJORA 3"],2)])
def test_debate_and_approval_are_bounded_and_private(env, observations, count):
    async def run():
        env.reviews = observations.copy()
        state = await submit(env, allow_write=True)
        assert state["state"] == "WAITING_APPROVAL" and not state["busy"]
        assert sum(c["sid"] == 4 for c in env.calls) == count
        assert not any(c["worker"] for c in env.calls)
        assert all(t["output"] is None and t["status"] == "pending" for t in state["plan"]["tasks"])
        for evt in env.events:
            assert set(evt) == {"timestamp","agent_id","role","state","current_task","log_snippet"}
            assert evt["state"] in {"idle", "thinking", "working", "done", "error"}
        assert "MEJORA" not in json.dumps(db.list_chat_messages("test"))
        assert "MEJORA" not in json.dumps(db.load_flows())
        original = version(state)
        with pytest.raises(HTTPException):
            await submit(env, "Apruebo", action="approve")
        with pytest.raises(HTTPException):
            await submit(env, "cambia algo", action="approve", **original)
        with pytest.raises(HTTPException):
            await submit(env, "Apruebo", allow_write=False, **original)
        changed = await submit(env, "No apruebo, elimina B", allow_write=False, **original)
        assert changed["state"] == "WAITING_APPROVAL" and changed["revision"] == 2
        assert not changed["allow_write"] and not any(c["worker"] for c in env.calls)
        with pytest.raises(HTTPException):
            await submit(env, "Apruebo", **original)
        env.engine = hierarchy.Coordinator(env.hub, env.roster, env.invoke)
        env.engine.recover()
        assert env.engine.view("test") == changed
        await submit(env, "Apruebo", wait=False, action="approve", **version(changed))
        with pytest.raises(HTTPException):
            await submit(env, "Apruebo", **version(changed))
        await env.engine.jobs["test"]
        assert not any(c["allow_write"] for c in env.calls)
        assert env.engine.view("test")["state"] == "COMPLETED"
        with pytest.raises(HTTPException):
            await submit(env, "Apruebo", **version(changed))
        assert {m["role"] for m in db.list_chat_messages("test")} == {"user", "leader"}
        assert db.list_chat_messages("test")[-1]["content"] == "Síntesis final"

    asyncio.run(run())


def test_parallel_work_isolated_direct_dependencies_without_batch_barrier(env):
    async def run():
        env.tasks = [task("a","A"), task("b","B"), task("c","C","a"), task("d","A","c","b")]
        b_started, c_started = asyncio.Event(), asyncio.Event()
        seen = {}

        async def worker(args):
            assert args["allow_write"] and args["images"] == []
            assert args["system"].startswith(WORKER.split("{{")[0])
            payload = json.loads(args["payload"])
            assert set(payload) == {"instruction", "dependencies"}
            k = payload["instruction"].split()[-1]
            seen[k] = payload["dependencies"]
            if k == "a":
                await b_started.wait()
            if k == "b":
                b_started.set()
                await c_started.wait()
            if k == "c":
                c_started.set()
            return answer(value="private-" + k)

        env.worker = worker
        s = await submit(env, allow_write=True, images=["user-image"])
        async with asyncio.timeout(3):
            final = await submit(env, "Apruebo", **version(s))
        assert seen == {"a":{}, "b":{}, "c":{"a":"private-a"}, "d":{"b":"private-b","c":"private-c"}}
        assert all(t["status"] == "done" for t in final["plan"]["tasks"])
        assert "private-" not in json.dumps([final,env.events,db.list_chat_messages("test")])
        assert set(env.results) == set(seen)

    asyncio.run(run())


@pytest.mark.parametrize("value,status", [("not json","error"), (answer("BLOCKED",None),"blocked"),
                                          (answer("ERROR",None),"error"), (answer("DONE",None),"error")])
def test_failures_only_block_descendants(env, value, status):
    async def run():
        env.tasks = [task("d","A","c"), task("c","B","a"), task("a","A"), task("b","B")]
        async def worker(args):
            return value if args["sid"] == 5 else answer()
        env.worker = worker
        state = await submit(env)
        final = await submit(env, "Apruebo", **version(state))
        assert [t["status"] for t in final["plan"]["tasks"]] == ["blocked","blocked",status,"done"]
        assert sum(c["worker"] for c in env.calls) == 2
        assert final["error"] and final["state"] == "COMPLETED"
    asyncio.run(run())


@pytest.mark.parametrize("tasks", [
    [], [task("a","A","a")], [task("a","A","b"),task("b","B","a")],
    [task("a","A"),task("a","A")], [task("a","A","missing")],
    [task("a","A"),task("b","B","a","a")], [dict(task("a","A"),status="done")],
    [dict(task("a","A"),output="forged")], [dict(task("a","A"),extra="bad")],
])
def test_invalid_plans_rejected(tasks):
    with pytest.raises(ValueError):
        parse(Plan, json.dumps({"plan_id": "p","objective": "x","tasks": tasks}))


def test_cancel_stops_processes_and_restart_never_replays(env):
    async def run():
        started = asyncio.Event()
        async def worker(_):
            started.set()
            await asyncio.Event().wait()
        env.worker = worker
        s = await submit(env)
        await submit(env, "Apruebo", wait=False, **version(s))
        await asyncio.wait_for(started.wait(), timeout=2)
        await env.engine.shutdown()
        env.engine.recover()
        assert env.engine.view("test")["state"] == "IDLE"
        assert not env.engine.jobs
        await submit(env, wait=False)
        assert (await env.engine.cancel("test"))["cancelled"]
        assert env.engine.view("test")["state"] == "IDLE"
        assert not env.engine.jobs
    asyncio.run(run())


def test_no_model_selected_outside_roster(env):
    async def run():
        env.tasks = [task("a","QA")]
        s = await submit(env)
        assert s["state"] == "IDLE" and s["error"] and not s["plan"]
        assert not any(c["worker"] for c in env.calls)
    asyncio.run(run())


def test_transport_failure_does_not_abort_committed_mission(env):
    async def run():
        env.hub.broadcast.side_effect = RuntimeError('disconnected')
        state = await submit(env)
        assert state['state'] == 'WAITING_APPROVAL'
        final = await submit(env, 'Apruebo', action='approve', **version(state))
        assert final['state'] == 'COMPLETED'
        assert db.load_flows()['test']['state'] == 'COMPLETED'
        assert sum(c['worker'] for c in env.calls) == 3
    asyncio.run(run())


def test_view_cannot_mutate_authoritative_flow(env):
    async def run():
        state = await submit(env)
        state['events'].clear()
        state['plan']['tasks'][0]['dependencies'].append('forged')
        fresh = env.engine.view('test')
        assert fresh['events']
        assert fresh['plan']['tasks'][0]['dependencies'] == []
    asyncio.run(run())


def test_inconsistent_dependencies_fail_without_busy_loop(env):
    async def run():
        state = await submit(env)
        # Simulate a damaged stored plan; public planning already validates DAGs.
        plan = env.engine.flows['test']['plan']
        plan['tasks'][0]['dependencies'] = ['c']
        await submit(env, 'Apruebo', action='approve', **version(state))
        state = env.engine.view('test')
        assert state['state'] == 'IDLE'
        assert not state['busy']
        assert state['error']
        assert not any(c['worker'] for c in env.calls)
        assert not env.engine.jobs
    asyncio.run(run())


@pytest.mark.parametrize("astra_available,expected", [(True, 1), (False, 5)])
def test_astra_leadership_survives_coordinator_restart(env, astra_available, expected):
    async def run():
        roster = {2: "B", 3: "C", 4: "QA", 5: "A"}
        if astra_available:
            roster[1] = "Astra"
        env.roster.side_effect = lambda: dict(roster)
        env.tasks = [task("a", "B")]
        assert hierarchy.new_flow()["leader_id"] == 1
        state = await submit(env)
        assert state["state"] == "WAITING_APPROVAL"
        assert state["leader_id"] == expected
        assert state["critic_id"] == 4
        assert all(c["sid"] == expected for c in env.calls if c["system"].startswith(LEADER))
        assert "Eres Astra" in LEADER
        assert not any(c["worker"] for c in env.calls)
        before = db.list_chat_messages("test")
        env.engine = hierarchy.Coordinator(env.hub, env.roster, env.invoke)
        env.engine.recover()
        assert env.engine.view("test") == state
        assert db.list_chat_messages("test") == before
        # Complete the restored mission, then start a new session.
        await submit(env, "Apruebo", **version(state))
        env.engine = hierarchy.Coordinator(env.hub, env.roster, env.invoke)
        env.engine.recover()
        state = await submit(env, "Nueva idea")
        assert state["leader_id"] == expected
    asyncio.run(run())


def test_network_changes_require_revision_and_do_not_reach_planners(env):
    async def run():
        state = await submit(env, allow_write=True)
        with pytest.raises(HTTPException):
            await submit(env, "Apruebo", allow_network=True, **version(state))
        changed = await submit(env, "Prueba el servidor", allow_network=True, **version(state))
        assert changed["allow_network"] and changed["revision"] == 2
        await submit(env, "Apruebo", **version(changed))
        assert all(bool(turn.get("allow_network")) == turn["worker"] for turn in env.calls)
    asyncio.run(run())


def test_opencode_is_worker_only(env):
    async def run():
        env.roster.side_effect = lambda: {7:"OpenCode", 2:"B", 3:"C"}
        env.tasks = [task("a", "OpenCode")]
        state = await submit(env, allow_write=True)
        assert (state["leader_id"], state["critic_id"]) == (2, 3)
        await submit(env, "Apruebo", **version(state))
        assert all((turn["sid"] == 7) == turn["worker"] for turn in env.calls)
    asyncio.run(run())


def test_two_accounts_deliver_downloads_only_to_the_approved_thread(env, monkeypatch, tmp_path):
    import re

    import odyssey_store
    import visual_review

    # The download contract runs without a browser. The real browser case is exercised separately.
    review = AsyncMock(return_value={"ok":True,"checked":["demo.html"],"issues":[]})
    monkeypatch.setattr(visual_review, "review", review)
    async def run():
        env.roster.side_effect = lambda: {3: "Silver", 5: "Bangboo"}
        env.tasks = [task("informe", "Silver")]
        monkeypatch.setattr(server.hub, "active_project", lambda: env.project)
        html = b"<!doctype html><title>demo</title>"

        async def worker(args):
            assert args["sid"] == 3 and args["allow_write"]
            folder = Path(args["cwd"]) / re.search(r"entregas-[a-f0-9]{32}", args["system"]).group()
            folder.mkdir()
            (folder / "Página de prueba.html").write_bytes(html)
            return answer()

        env.worker = worker
        pending = await submit(env, allow_write=True)
        assert pending["state"] == "WAITING_APPROVAL"
        assert not any(call["worker"] for call in env.calls)
        assert not any(tmp_path.glob("entregas-*"))
        done = await submit(env, "Apruebo", **version(pending))
        assert done["state"] == "COMPLETED"
        review.assert_awaited_once()
        item = db.list_chat_messages("test", preview=True)[-1]["deliveries"][0]
        assert item == {"id": item["id"], "name": "Página de prueba.html", "size": len(html)}
        assert env.results["informe"]["deliveries"] == [item["name"]]
        assert db.read_delivery("other", item["id"]) is None
        next(tmp_path.glob("entregas-*/*.html")).unlink()
        response = await server.api_chat_delivery(item["id"])
        assert response.body == html
        assert response.headers["content-type"] == "application/octet-stream"
        assert response.headers["content-disposition"].startswith("attachment;")
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "sandbox" in response.headers["content-security-policy"]
        odyssey_store.create("test", "Otro hilo")
        with pytest.raises(HTTPException) as err:
            await server.api_chat_delivery(item["id"])
        assert err.value.status_code == 404
        odyssey_store.switch("test", "main")
        assert db.read_delivery("test", item["id"])["content"] == html
        db.clear_chat_messages("test")
        with db._conn() as con:
            assert con.execute("SELECT count(*) FROM chat_deliveries").fetchone()[0] == 0

    asyncio.run(run())


@pytest.mark.parametrize("status", ["BLOCKED", "ERROR", "DONE"])
def test_no_download_from_failed_or_read_only_worker(env, status):
    async def run():
        env.tasks = [task("doc", "A")]

        async def worker(args):
            if status == "DONE":
                assert not args["allow_write"] and "entregas-" not in args["system"]
            return answer(status)

        env.worker = worker
        pending = await submit(env, allow_write=status != "DONE")
        await submit(env, "Apruebo", **version(pending))
        assert not any(m.get("deliveries") for m in db.list_chat_messages("test"))

    asyncio.run(run())


def test_worker_timeout_shows_safe_reason_without_repeating(env):
    async def run():
        env.tasks = [task("a", "A"), task("b", "B", "a")]

        async def worker(_):
            raise RuntimeError("Se agotó el tiempo de respuesta. log interno confidencial")

        env.worker = worker
        state = await submit(env, allow_write=True)
        final = await submit(env, "Apruebo", **version(state))
        assert not final["busy"] and final["state"] == "COMPLETED"
        assert sum(c["worker"] for c in env.calls) == 1
        assert "Tiempo agotado" in final["task_issues"]["a"]
        assert "anterior" in final["task_issues"]["b"]
        assert "confidencial" not in str(final) + str(db.list_chat_messages("test"))

    asyncio.run(run())


def test_admin_requires_matching_plan_and_terminal(env, monkeypatch):
    execute = AsyncMock(return_value={"status": "DONE", "summary": "ok", "output": "ok", "error_detail": None})
    monkeypatch.setattr(hierarchy.admin_ops, "execute", execute)
    env.tasks = [dict(task("admin","A"), instruction='ADMIN ["systemctl","stop","example.service"]')]

    async def run():
        with pytest.raises(HTTPException):
            await submit(env, mode="chat", allow_admin=True, allow_write=True)
        initial = await submit(env, allow_admin=True, allow_write=True)
        assert initial["state"] == "WAITING_APPROVAL" and initial["allow_admin"]
        with pytest.raises(HTTPException):
            await submit(env, "Apruebo", **version(initial))
        execute.assert_not_awaited()
        final = await submit(env, "Apruebo", allow_admin=True, allow_write=True, **version(initial))
        execute.assert_awaited_once_with(["/usr/bin/systemctl","stop","example.service"])
        assert final["plan"]["tasks"][0]["status"] == "done"
    asyncio.run(run())


def test_mobile_ticket_tracks_only_approving_browser(env, monkeypatch):
    import mobile_approval
    called = False

    async def approved(argv):
        nonlocal called
        ticket = mobile_approval.current(argv)
        assert ticket is not None and ticket.owner == "approver"
        view = env.engine.view("test")
        assert view["admin_pending"] and ticket.token not in str(view)
        assert ticket.public not in str(db.load_flows())
        called = True
        return {"status": "DONE", "summary": "ok", "output": "ok", "error_detail": None}

    monkeypatch.setattr(hierarchy.admin_ops, "execute", approved)
    env.tasks = [dict(task("service","A"), instruction='ADMIN ["systemctl","stop","example.service"]')]

    async def run():
        initial = await submit(env, allow_admin=True, allow_write=True)
        assert not mobile_approval.pending("test")
        approval = server.ChatReq(project_id="test", message="Apruebo", allow_admin=True,
                                  allow_write=True, **version(initial))
        await env.engine.submit(env.project, approval, owner="approver")
        await env.engine.jobs["test"]
        assert called and not mobile_approval.pending("test")
        assert not env.engine.view("test").get("admin_pending")
    asyncio.run(run())


def test_mobile_probe_reports_only_verified_root(env, monkeypatch):
    import mobile_approval

    async def check(argv):
        assert argv == ["/usr/bin/id", "-u"]
        mobile_approval.current(argv).verified_uid = 0
        return 0

    monkeypatch.setattr(hierarchy.admin_ops, "request", check)
    env.tasks = [dict(task("probe","A"), instruction='ADMIN ["id","-u"]')]

    async def run():
        initial = await submit(env, allow_admin=True, allow_write=True)
        approval = server.ChatReq(project_id="test", message="Apruebo", allow_admin=True,
                                  allow_write=True, **version(initial))
        await env.engine.submit(env.project, approval, owner="approver")
        await env.engine.jobs["test"]
        final = db.list_chat_messages("test", 1)[0]["content"]
        assert "sudo id -u" in final and "0 (root)" in final
        assert db.read_flow("test")["plan"]["tasks"][0]["output"] == final
        assert env.engine.view("test")["state"] == "COMPLETED"
        assert not hasattr(env, "results")
    asyncio.run(run())


@pytest.mark.parametrize("sid", [1, 2, 3, 4, 5, 7])
def test_program_each_unit_needs_mobile_and_plan(env, monkeypatch, sid, system_program_fixture):
    import mobile_approval
    labels={i:f"UNIT-{i:02}" for i in (1,2,3,4,5,7)}
    env.roster.side_effect=lambda: dict(labels)
    role=labels[sid]+(hierarchy.admin_ops.ADMIN_ONLY if sid in (1,4) else "")
    env.tasks=[dict(task("test",role),instruction='ADMIN_EXEC ["/usr/bin/true"]')]
    authorized=AsyncMock(return_value=0)
    monkeypatch.setattr(mobile_approval, "authorize", authorized)
    monkeypatch.setattr(hierarchy.admin_ops, "request", AsyncMock(side_effect=AssertionError("local fallback")))
    async def run():
        initial = await submit(env, allow_admin=True, allow_write=True)
        assert initial["state"]=="WAITING_APPROVAL"
        approval=server.ChatReq(project_id="test",message="Apruebo",allow_admin=True,allow_write=True,**version(initial))
        with pytest.raises(HTTPException):
            await env.engine.submit(env.project,approval)
        await env.engine.submit(env.project,approval,owner="phone")
        job=env.engine.jobs["test"]
        async with asyncio.timeout(15):
            while not mobile_approval.pending("test") and not job.done():
                await asyncio.sleep(.01)
            authorized.assert_not_called()
            item=mobile_approval._pending
            assert item and item.program.worker==role and item.owner=="phone"
            item.answer.set_result(b"simulated")
            await job
        authorized.assert_awaited_once()
        assert env.engine.view("test")["plan"]["tasks"][0]["status"]=="done"
        hierarchy.admin_ops.request.assert_not_called()
        assert not any(c["worker"] for c in env.calls)
    asyncio.run(run())


def test_skill_approval_pins_bytes_and_keeps_tool_project_local(env, monkeypatch, tmp_path):
    import studio_skills as skills

    monkeypatch.setattr(skills, "HOME", tmp_path)
    folder = tmp_path / "layout"
    folder.mkdir()
    guide = folder / "SKILL.md"
    guide.write_text("Guía probada")
    (folder / "setup.py").write_text("raise RuntimeError('No ejecutar')")
    entry = skills.preview("test", "local:layout")
    with pytest.raises(ValueError):
        skills.preview("other", "local:layout", entry["digest"])
    guide.write_text("Reemplazo no aprobado")

    async def run():
        state = await submit(env, "/instalar local:layout " + entry["digest"], allow_write=True)
        assert state["state"] == "WAITING_APPROVAL"
        assert not skills.installed("test")
        with pytest.raises(HTTPException):
            await submit(env, "Cambia el origen", **version(state))
        with pytest.raises(HTTPException):
            await submit(env, "Apruebo", allow_network=True, **version(state))
        assert not skills.installed("test")
        state = await submit(env, "Apruebo", action="approve", **version(state))
        assert state["state"] == "COMPLETED"
        assert state["plan"]["tasks"][0]["status"] == "done"
        assert not skills.active("test") and not skills.installed("other")
        assert skills.installed("test")[0]["digest"] == entry["digest"]
        assert not env.calls
        with db._conn() as con:
            con.execute("UPDATE studio_guides SET active=1 WHERE pid='test'")
        next_plan = await submit(env, "Prueba con la guía")
        await submit(env, "Apruebo", **version(next_plan))
        workers = [json.loads(c["payload"]) for c in env.calls if c["worker"]]
        assert workers and all(w["skills"][0]["guide"] == "Guía probada" for w in workers)

    asyncio.run(run())


@pytest.mark.parametrize("source", [
    "https://github.com.bad.example/u/r/tree/main/t", "https://github.com/a/b/tree/main/../x",
    "https://github.com/a/b/tree/main/%2e%2e", "file:///tmp", "local:../../etc",
])
def test_skill_rejects_untrusted_origins(source):
    import studio_skills
    with pytest.raises(ValueError):
        studio_skills.locate(source)


def test_reference_search_delivers_real_image_and_credits_without_a_model(env, monkeypatch):
    from io import BytesIO

    from PIL import Image

    import studio_references as refs

    assert refs.query("mándame imágenes de aves") == "aves"
    assert not refs.query("/refactoriza el archivo")
    sample = BytesIO()
    Image.new("RGB", (150, 100), "blue").save(sample, "PNG")
    monkeypatch.setattr(refs, "read_url", lambda url, size: sample.getvalue())
    asyncio.run(submit(env, "/referencias A1", mode="chat"))
    msg = db.list_chat_messages("test")[-1]
    assert msg["sources"][0]["url"].startswith("https://github.com/")
    assert not env.calls
    key = msg["deliveries"][0]["id"]
    assert db.read_delivery("other", key) is None
    assert Image.open(BytesIO(db.read_delivery("test", key)["content"])).format == "JPEG"


def test_chat_skill_proposal_neither_fetches_nor_installs(env, monkeypatch):
    import studio_skills as skills
    monkeypatch.setattr(skills, "read_url", lambda *_: pytest.fail("no silent downloads"))
    name = skills.CATALOG["official"][0]
    asyncio.run(submit(env, "instala la skill " + name, mode="chat"))
    assert db.list_chat_messages("test")[-1]["content"].endswith("/instalar " + name)
    assert not env.calls and not skills.installed("test")


def test_reference_preview_only_fetches_curated_sources_and_reuses_original(monkeypatch):
    from io import BytesIO

    from PIL import Image

    import studio_references as refs

    stream = BytesIO()
    Image.new("RGB", (600, 400), "red").save(stream, "PNG")
    calls = []
    monkeypatch.setattr(refs, "read_url", lambda url, limit: calls.append(url) or stream.getvalue())
    refs._original.cache_clear()
    refs._thumb.cache_clear()
    try:
        assert asyncio.run(refs.sample("https://example.invalid/", True)) is None
        data = asyncio.run(refs.sample("B2", True))
        assert Image.open(BytesIO(data)).size == (360, 240)
        original = asyncio.run(refs.sample("B2", False))
        assert Image.open(BytesIO(original)).size == (600, 400)
        assert calls == [refs._fixed["B2"]]
    finally:
        refs._original.cache_clear()
        refs._thumb.cache_clear()


def test_complete_package_requires_browser_and_uses_reviewed_scripts(env, tmp_path, monkeypatch):
    import uuid

    import studio_packages as packs
    import studio_skills as skills

    monkeypatch.setattr(skills, "HOME", tmp_path)
    root = tmp_path / "demo"
    (root / "scripts").mkdir(parents=True)
    (root / "SKILL.md").write_text("Guía completa")
    script = root / "scripts/test.py"
    script.write_text("print('aprobado')")
    info = skills.preview("test", "local:demo")
    version_id = packs.prepare("test", info["source"], None, root, None, info["digest"])
    assert not packs.load("other", info["source"], version_id)
    script.write_text("raise ValueError('archivo cambiado')")
    assert skills.preview("test", info["source"], version_id)["package"]["scripts"] == ["scripts/test.py"]

    async def run():
        flow = await submit(env, "/instalar local:demo " + version_id, allow_write=True)
        assert flow["state"] == "WAITING_APPROVAL" and flow["skill_install"]["full"]
        assert not packs.base("test").exists()
        with pytest.raises(HTTPException) as denied:
            await submit(env, "Apruebo", action="approve", **version(flow))
        assert denied.value.status_code == 403 and not skills.installed("test")
        owner = "b" * 64
        db.add_attachment_session(owner)
        req = server.ChatReq(project_id="test", message="Apruebo", action="approve",
                             send_key=uuid.uuid4().hex, **version(flow))
        await env.engine.submit(env.project, req, owner=owner)
        await env.engine.jobs["test"]
        assert skills.installed("test")[0]["full"] and not skills.active("test")
        assert next(packs.base("test").glob("*/skill/scripts/test.py")).read_text() == "print('aprobado')"
        with db._conn() as con:
            con.execute("UPDATE studio_guides SET active=1 WHERE pid='test'")
        assert skills.context("test", skills.active("test"))[0]["scripts"] == ["scripts/test.py"]
    asyncio.run(run())


def test_many_skills_share_context_without_dropping_entries(env):
    import studio_skills as skills
    with db._conn() as con:
        for i in range(12):
            name, text = f"test-{i}", str(i) * 20000
            con.execute("INSERT INTO studio_guides VALUES(?,?,?,?,?,1,0)",
                        ("test", name, name, skills.digest(text), text))
    guides = skills.context("test", skills.active("test"))
    assert len(guides) == 12
    assert sum(len(g["guide"]) for g in guides) == 30000


def test_review_rejects_private_files_traversal_and_local_dependencies(tmp_path):
    import studio_packages as packs
    for path in ("../outside", "/tmp/x", ".npmrc", ".env", "scripts/../../private", "a/b.key"):
        with pytest.raises(ValueError):
            packs._path(path)
    for dep in ("-r ../etc", "git+https://malicious.invalid", "pkg @ file:///tmp/demo"):
        with pytest.raises(ValueError):
            packs._dependencies({"requirements.txt": dep.encode()}, tmp_path)


@pytest.mark.parametrize('with_opencode', [False, True])
def test_claude_counts_as_planner_with_one_codex_reviewer(env, monkeypatch, with_opencode):
    async def run():
        monkeypatch.setattr(hierarchy.chat_access, 'claude_status', AsyncMock(return_value={'connected': True}))
        monkeypatch.setattr(hierarchy.odyssey_store, 'active', lambda _pid: server.ChatReq(message='probe').thread_id)
        roster = {5: 'A'}
        if with_opencode:
            roster[7] = 'OpenCode'
        env.roster.side_effect = lambda: dict(roster)
        env.tasks = [task('a', 'OpenCode' if with_opencode else 'A')]
        state = await submit(env, agent_id=hierarchy.chat_access.CLAUDE)
        assert state['state'] == 'WAITING_APPROVAL'
        assert (state['leader_id'], state['critic_id']) == (8, 5)
        assert not any(c['worker'] for c in env.calls)
        await submit(env, 'Apruebo', action='approve', **version(state))
        assert env.engine.view('test')['state'] == 'COMPLETED'
        assert all(c['sid'] != 8 for c in env.calls if c['worker'])
    asyncio.run(run())


def test_claude_still_requires_an_independent_reviewer(env, monkeypatch):
    async def run():
        monkeypatch.setattr(hierarchy.chat_access, 'claude_status', AsyncMock(return_value={'connected': True}))
        monkeypatch.setattr(hierarchy.odyssey_store, 'active', lambda _pid: server.ChatReq(message='probe').thread_id)
        env.roster.side_effect = lambda: {7: 'OpenCode'}
        state = await submit(env, agent_id=hierarchy.chat_access.CLAUDE)
        assert state['state'] == 'IDLE'
        assert 'revisora' in state['error']
        assert not env.calls
    asyncio.run(run())
