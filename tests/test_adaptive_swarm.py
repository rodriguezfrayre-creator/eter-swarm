# ruff: noqa: F811
"""Offline regression tests for adaptive missions. Never dispatch a real provider."""

import asyncio
import json
from pathlib import Path

import pytest
from test_hierarchy import answer, env, submit, task, version  # noqa: F401

import db
import hierarchy
import mission_checks
import mission_control
import mission_design
import mission_guard
import mission_index
import mission_insights
import mission_strategy
from mission_workspace import Workspace, WorkspaceConflict


@pytest.mark.asyncio
async def test_flash_approval_once_and_evidence(env, tmp_path):
    src = tmp_path / "README.md"
    src.write_text("holaa")

    async def edit(args):
        assert args["allow_write"]
        (Path(args["cwd"]) / src.name).write_text("hola")
        return answer()

    env.worker = edit
    pending = await submit(env, "Corrige la ortografía de README.md", allow_write=True)
    assert pending["strategy"] == "Flash" and not env.calls
    assert src.read_text() == "holaa"
    done = await submit(env, "Apruebo", **version(pending))
    assert src.read_text() == "hola" and len(env.calls) == 1
    assert done["verified"]["level"] == "sin verificar"
    assert mission_insights.stats("test")[0]["unverified"] == 1
    assert done["can_rollback"]


@pytest.mark.asyncio
async def test_flash_no_extraneous_writes(env, tmp_path):
    async def edit(args):
        (Path(args["cwd"]) / "extra.py").write_text("pass")
        return answer()

    env.worker = edit
    pending = await submit(env, "Corrige un typo en README.md", allow_write=True)
    done = await submit(env, "Apruebo", **version(pending))
    assert done["error"] and not (tmp_path / "extra.py").exists()


@pytest.mark.asyncio
async def test_flash_revision_new_plan(env):
    pending = await submit(env, "Resume README.md")
    revised = await submit(env, "Audita también la arquitectura", **version(pending))
    assert revised["strategy"] == "Deep Swarm" and revised["revision"] == 2
    assert not any(c["worker"] for c in env.calls)


@pytest.mark.asyncio
async def test_one_account_read_only(env):
    env.roster.side_effect = lambda: {5: "A · solo lectura"}
    pending = await submit(env, "Resume README.md")
    assert pending["state"] == "WAITING_APPROVAL"
    await submit(env, "Apruebo", **version(pending))
    assert len(env.calls) == 1 and not env.calls[0]["allow_write"]


@pytest.mark.parametrize(
    "text,mode,count",
    [
        ("Corrige la suma en total.py", "Normal", 3),
        ("Audita seguridad y refactoriza el backend", "Deep Swarm", 5),
        ("Resume docs/nota.md", "Flash", 0),
        ("Resume ../privado.md", "Normal", 3),
    ],
)
@pytest.mark.asyncio
async def test_review_limits(env, text, mode, count):
    env.reviews = ["MEJORA primera", "MEJORA segunda"]
    state = await submit(env, text)
    assert state["strategy"] == mode and len(env.calls) == count
    assert state["state"] == "WAITING_APPROVAL" and not any(
        c["worker"] for c in env.calls
    )


@pytest.mark.asyncio
async def test_network_never_flash(env):
    state = await submit(env, "Resume README.md", allow_network=True, allow_write=True)
    assert state["strategy"] == "Deep Swarm" and len(env.calls) == 2


@pytest.mark.asyncio
async def test_shared_file_serialized(env, tmp_path):
    env.tasks = [
        dict(task("one", "A"), instruction="Modifica src/demo.py"),
        dict(task("two", "C"), instruction="Actualiza demo.py"),
    ]
    active = set()

    async def worker(args):
        assert not active
        active.add(args["sid"])
        await asyncio.sleep(0.02)
        active.clear()
        return answer()

    env.worker = worker
    p = await submit(env, "Corrige demo.py", allow_write=True)
    done = await submit(env, "Apruebo", **version(p))
    assert all(t["status"] == "done" for t in done["plan"]["tasks"])


@pytest.mark.asyncio
async def test_selective_preflight_before_calls(env, tmp_path, monkeypatch):
    monkeypatch.setattr(mission_strategy, "MAX_TREE_BYTES", 10)
    (tmp_path / "large.bin").write_bytes(bytes(25))
    (tmp_path / "x.py").write_text("x=1")
    state = await submit(env, "Corrige x.py", allow_write=True)
    assert state["inventory"]["files"] == 1 and "scope" not in state
    flow = env.engine.flows["test"]
    assert flow["scope"] == ["x.py"]
    assert (
        hierarchy.plan_fingerprint(dict(flow, scope=["wrong.py"]))
        != flow["plan_fingerprint"]
    )


@pytest.mark.asyncio
async def test_impossible_target_zero_calls(env, tmp_path, monkeypatch):
    monkeypatch.setattr(mission_strategy, "MAX_FILE_BYTES", 8)
    (tmp_path / "data.csv").write_bytes(bytes(15))
    state = await submit(env, "Modifica data.csv", allow_write=True)
    assert not env.calls and "8 MiB" in state["error"]


def test_selected_tree_rollback_and_hidden_collision(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "x.py").write_text("pass")
    (root / "data.bin").write_bytes(b"original")
    store = tmp_path / "storage"
    ws = Workspace(root, store, scope=["x.py"])
    tree = ws.prepare()
    assert not (tree / "data.bin").exists()
    with pytest.raises(WorkspaceConflict):
        Workspace(root, store).prepare()
    (tree / "data.bin").write_text("wrong")
    with pytest.raises(WorkspaceConflict):
        ws.commit()
    (tree / "data.bin").unlink()
    (tree / "x.py").write_text("x=2")
    assert ws.commit() == ["x.py"]
    ws.rollback()
    assert (root / "data.bin").read_bytes() == b"original" and (
        root / "x.py"
    ).read_text() == "pass"


@pytest.mark.asyncio
async def test_syntax_only_explicit(tmp_path):
    (tmp_path / "total.py").write_text("def total(a,b):return a-b")
    r = await mission_checks.verify(tmp_path, ["total.py"], tmp_path, [])
    assert r["level"] == "parcial" and r["checked"] == ["Python"]


@pytest.mark.asyncio
async def test_autodiscovery_isolated(monkeypatch, tmp_path):
    (tmp_path / "test_total.py").write_text("def test_math():assert False")
    (tmp_path / "total.py").write_text("pass")
    calls = []

    async def fake(argv, *args):
        calls.append(argv)
        return (1, "FAILED test_total.py::test_math") if "pytest" in argv else (0, "")

    monkeypatch.setattr(mission_checks, "command", fake)
    r = await mission_checks.verify(tmp_path, ["total.py"], tmp_path, [])
    assert not r["ok"] and "tests" in r["categories"]
    assert "--unshare-all" in calls[-1] and "--ro-bind" in calls[-1]


@pytest.mark.asyncio
async def test_history_routes_only_compatible_models(env, tmp_path):
    env.tasks = [dict(task("edit", "A"), instruction="Corrige x.py")]
    for i in range(3):

        async def worker(args, i=i):
            (Path(args["cwd"]) / "x.py").write_text("x=" + str(i))
            return answer()

        env.worker = worker
        pending = await submit(env, "Corrige x.py", allow_write=True)
        db.append_mission_event(
            pending["mission_id"],
            1,
            "model_usage",
            "edit",
            {"input_tokens": 101, "output_tokens": 12, "model": "win"},
        )
        await submit(env, "Apruebo", **version(pending))
    a = mission_insights.advice("test", "código")
    assert mission_insights.favorites(a["ranked"]) == [5]
    assert a["ranked"][0]["tokens"] == 339
    assert mission_insights.stats("other") == []
    c = {"model": "base", "effort": "medium", "reason": "Auto"}

    def select(q, images=False, sid=5):
        return mission_insights.pick_model(
            c,
            a["ranked"],
            sid,
            [{"slug": "win", "efforts": ["medium"]}],
            {"primary_free": q},
            images,
        )["model"]

    assert (
        select(80) == "win"
        and select(39) == "base"
        and select(80, True) == "base"
        and select(80, sid=2) == "base"
    )
    mission_insights.undo(env.engine.flows["test"])
    assert mission_insights.stats("test")[0]["failed"] == 1


@pytest.mark.asyncio
async def test_design_contract(env):
    p = await submit(
        env, "Diseña una interfaz minimalista en #112233", allow_write=True
    )
    assert (
        p["design"]["palette"] == ["#112233"] and "minimalista" in p["design"]["style"]
    )
    assert "Dirección visual" in env.calls[0]["system"]
    assert mission_design.preferences("evita el estilo minimalista") == []


def test_index_incremental(tmp_path):
    fn = mission_index.observe
    a = fn(tmp_path, "demo.py", b"def old_function(): pass")
    assert a and a is fn(tmp_path, "demo.py", b"def old_function(): pass")
    b = fn(tmp_path, "demo.py", b"def new_function(): pass")
    assert a != b
    assert mission_index.candidates({"demo.py": b}, "Revisa new_function")[
        "symbols"
    ] == [("demo.py", ["new_function"])]


@pytest.mark.parametrize("provider", ["codex", "claude", "opencode"])
def test_guard(provider):
    event = {
        "codex": {
            "type": "item.completed",
            "item": {
                "type": "command_execution",
                "command": "pytest",
                "aggregated_output": "failure",
                "exit_code": 1,
            },
        },
        "opencode": {
            "type": "tool_use",
            "part": {
                "tool": "exec",
                "state": {"status": "completed", "input": "pytest", "output": "error"},
            },
        },
        "claude": {
            "type": "assistant",
            "message": {
                "content": [{"type": "tool_use", "name": "exec", "input": "pytest"}]
            },
        },
    }[provider]
    guard = mission_guard.Guard()
    line = json.dumps(event).encode() + b"\n"
    guard.feed(line * 3)
    with pytest.raises(mission_guard.StopLoop):
        guard.feed(line * 8)


def test_guard_ignores_progress():
    g = mission_guard.Guard()
    for i in range(20):
        g.detect("pytest", i, 0)


def test_summaries_keep_original():
    raw = {"a": {"output": "first" + "x" * 100000 + "last"}}
    clipped = mission_strategy.summary_data(raw)["a"]["output"]
    assert (
        len(clipped) < 19000
        and clipped.startswith("first")
        and clipped.endswith("last")
    )
    assert len(raw["a"]["output"]) > 100000


def test_recovery_bounded():
    flow = dict(  # noqa: C408
        state="EXECUTING", isolate=True, stage_key="a", plan={"tasks": []}, revision=1
    )
    for _ in range(3):
        assert mission_control.recoverable(flow)
        mission_control.checkpoint(flow)
        flow.update(state="EXECUTING")
    assert not mission_control.recoverable(flow)


@pytest.mark.asyncio
async def test_escalate_critical_review(env):
    env.reviews = ["CRÍTICO falta un requisito"]
    state = await submit(env, "Corrige total.py")
    assert state["strategy"] == "Deep Swarm" and len(env.calls) == 4


@pytest.mark.asyncio
async def test_recovery_replaces_missing_worker_only_after_approval(env, tmp_path):
    env.tasks = [task("first", "A"), task("second", "C", "first")]
    called = []

    async def worker(args):
        called.append(args["sid"])
        if args["sid"] == 3:
            return answer("BLOCKED", None)
        (Path(args["cwd"]) / ("code" + str(args["sid"]) + ".py")).write_text("x=1")
        return answer()

    env.worker = worker
    initial = await submit(env, allow_write=True)
    pending = await submit(env, "Apruebo", **version(initial))
    assert pending["can_resume"]
    env.roster.side_effect = lambda: {1: "Astra", 2: "B", 4: "QA", 5: "A"}
    await env.engine.resume(
        env.project, "main", pending["plan"]["plan_id"], pending["revision"]
    )
    recovery = env.engine.view("test")
    assert recovery["plan"]["tasks"][1]["role"] == "B" and called == [5, 3]
    done = await submit(env, "Apruebo", **version(recovery))
    assert called == [5, 3, 2] and done["applied"] == 2


@pytest.mark.asyncio
async def test_global_ceiling(env):
    high = active = 0

    async def work(*args):
        nonlocal high, active
        active += 1
        high = max(active, high)
        await asyncio.sleep(0.01)
        active -= 1

    env.engine.work = work
    await asyncio.gather(
        *(env.engine.limited_work(None, None, None, None, None, None) for _ in range(9))
    )
    assert high == 3
