# ruff: noqa: F811
"""Exercise the real state machine, including approval and the SQLite checkpoints."""

import asyncio
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from test_hierarchy import (
    answer,
    env,  # noqa: F401
    submit,
    task,
    version,
)

import mission_checks
import mission_control
from hierarchy_provider import CapacityBeforeStart


def test_repair_only_once_rechecks_before_applying_and_restores(env, tmp_path):
    file = tmp_path / "example.py"
    file.write_text("value = 0")
    env.tasks = [task("fix", "A")]
    attempts = []

    async def worker(args):
        staging = Path(args["cwd"])
        assert staging != tmp_path and file.read_text() == "value = 0"
        attempts.append(json.loads(args["payload"]))
        if len(attempts) == 1:
            (staging / "example.py").write_text("value = ")
        else:
            assert not args.get("allow_network")
            assert "Python" in attempts[-1]["issues"][0]
            (staging / "example.py").write_text("value = 1")
        return answer()

    async def run():
        env.worker = worker
        s = await submit(env, allow_write=True)
        assert "isolate" in s and not attempts
        done = await submit(env, "Apruebo", **version(s))
        assert done["verified"]["ok"] and done["can_rollback"] and len(attempts) == 2
        assert file.read_text() == "value = 1"
        assert "stage_key" not in done
        with pytest.raises(HTTPException):
            await env.engine.rollback(env.project, "main", s["plan"]["plan_id"], 0)
        file.write_text("external")
        with pytest.raises(HTTPException):
            await env.engine.rollback(
                env.project, "main", s["plan"]["plan_id"], s["revision"]
            )
        assert file.read_text() == "external"
        file.write_text("value = 1")
        await env.engine.rollback(
            env.project, "main", s["plan"]["plan_id"], s["revision"]
        )
        assert file.read_text() == "value = 0"
        assert not env.engine.view("test")["can_rollback"]

    asyncio.run(run())


@pytest.mark.parametrize("outside", [False, True])
def test_repair_cannot_expand_scope_or_publish_invalid_changes(env, tmp_path, outside):
    env.tasks = [task("code", "A")]
    attempts = []

    async def worker(args):
        attempts.append(1)
        root = Path(args["cwd"])
        (root / "main.py").write_text("if")
        if len(attempts) == 2 and outside:
            (root / "main.py").write_text("pass")
            (root / "unrelated.txt").write_text("no")
        return answer()

    async def run():
        env.worker = worker
        s = await submit(env, allow_write=True)
        done = await submit(env, "Apruebo", **version(s))
        assert done["error"] and not done.get("applied") and len(attempts) == 2
        assert not any((tmp_path / p).exists() for p in ["main.py", "unrelated.txt"])

    asyncio.run(run())


def test_resume_staged_dag_only_after_new_approval(env, tmp_path):
    env.tasks = [task("first", "A"), task("last", "C", "first")]

    async def run():
        started = asyncio.Event()
        calls = []

        async def worker(args):
            calls.append(args["sid"])
            root = Path(args["cwd"])
            if len(calls) == 1:
                (root / "first.txt").write_text("ok")
                return answer(value="private evidence")
            if len(calls) == 2:
                started.set()
                await asyncio.Event().wait()
            assert (root / "first.txt").read_text() == "ok"
            assert json.loads(args["payload"])["dependencies"] == {
                "first": "private evidence"
            }
            (root / "last.txt").write_text("ok")
            return answer()

        env.worker = worker
        first = await submit(env, allow_write=True)
        await submit(env, "Apruebo", wait=False, **version(first))
        await asyncio.wait_for(started.wait(), 3)
        await env.engine.shutdown()
        assert not (tmp_path / "first.txt").exists()
        env.engine.recover()
        pending = env.engine.view("test")
        assert pending["state"] == "WAITING_APPROVAL" and pending["recovery"]
        assert calls == [5, 3] and "private evidence" not in str(pending)
        with pytest.raises(HTTPException):
            await submit(env, "Apruebo", **version(first))
        done = await submit(env, "Apruebo", **version(pending))
        assert calls == [5, 3, 3] and done["applied"] == 2
        assert (tmp_path / "last.txt").read_text() == "ok"

    asyncio.run(run())


@pytest.mark.parametrize(
    "reason",
    [
        "allow_network",
        "allow_admin",
        "skill_install",
        "had_files",
        "had_deliveries",
        "applying",
        "applied",
    ],
)
def test_no_sensitive_replays(reason):
    flow = {
        "state": "EXECUTING",
        "isolate": True,
        "stage_key": "a" * 32,
        "plan": {"tasks": [1]},
    }
    assert not mission_control.recoverable({**flow, reason: True})


def test_failover_only_before_start_and_only_to_approved_participant(env):
    async def run():
        env.tasks = [task("first", "A"), task("next", "C", "first")]
        attempts = []

        async def worker(args):
            attempts.append(args["sid"])
            if len(attempts) == 1:
                raise CapacityBeforeStart("saturado")
            return answer()

        env.worker = worker
        initial = await submit(env, allow_write=True)
        final = await submit(env, "Apruebo", **version(initial))
        assert attempts == [5, 3, 3]
        assert all(t["status"] == "done" for t in final["plan"]["tasks"])

    asyncio.run(run())


def test_gate_rejects_shell_and_unapproved_script(tmp_path):
    for command in [
        "bash -c echo",
        "python -c print(1)",
        "curl http://example.com",
        "rm -rf .",
    ]:
        with pytest.raises(ValueError):
            mission_checks.gate(tmp_path, tmp_path, command)


def test_blocked_local_requires_explicit_second_decision(env, tmp_path):
    env.tasks = [task("starter", "A"), task("blocked", "C", "starter")]
    calls = []

    async def worker(args):
        calls.append(args["sid"])
        if len(calls) == 2:
            return answer("BLOCKED", None)
        (Path(args["cwd"]) / f"{args['sid']}.txt").write_text("done")
        return answer()

    async def run():
        env.worker = worker
        s = await submit(env, allow_write=True)
        pending = await submit(env, "Apruebo", **version(s))
        assert pending["can_resume"] and not (tmp_path / "5.txt").exists()
        await env.engine.resume(
            env.project, "main", s["plan"]["plan_id"], s["revision"]
        )
        revised = env.engine.view("test")
        assert revised["state"] == "WAITING_APPROVAL" and calls == [5, 3]
        assert revised["completed_steps"] == ["starter"]
        done = await submit(env, "Apruebo", **version(revised))
        assert calls == [5, 3, 3] and done["applied"] == 2

    asyncio.run(run())
