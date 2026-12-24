"""Use the real approval state machine and isolated worktree with offline providers."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from test_hierarchy import answer, env, submit, task, version  # noqa: F401

import agent_registry as registry
import agent_tools
import chat_access
import hierarchy_provider
import swarm_browser


@pytest.fixture
def team(env, tmp_path, monkeypatch):  # noqa: F811
    a = {
        "id": 9,
        "code": "UNIT-09",
        "handle": "nova",
        "role": "Desarrollo",
        "name": "Nova",
        "enabled": True,
        "connector": "lmstudio",
        "model": "demo",
        "revision": 1,
    }
    env.hub.config = {"agents": [a]}
    env.hub.agent_checks = {9: True}
    env.hub.agent_busy = lambda: False
    env.hub.agent_profile = lambda sid: tmp_path / f"profile-{sid}"
    env.hub.agent_codex = "codex"
    env.hub.check_personal = AsyncMock(return_value=True)
    env.agent = a
    env.actions = []
    env.web = []

    def browse(name, args):
        env.web.append((name, args))
        return {"title": "Contenido público"}

    monkeypatch.setattr(swarm_browser, "browse", browse)

    def api(conn, model, key, messages):
        data = json.loads(messages[1]["content"])
        if data.get("phase") == "PLANNING":
            assert "swarm_tool" not in messages[0]["content"]
            role = next(s for s in data["roles"] if s.startswith("UNIT-09"))
            return json.dumps(
                {
                    "plan_id": data["plan_id"],
                    "objective": "Proyecto",
                    "tasks": [task("update", role)],
                }
            )
        if data.get("phase") == "COMPLETED":
            return "Finalizado"
        idx = (len(messages) - 2) // 2
        if idx:
            env.actions.append(json.loads(messages[-1]["content"])["swarm_result"])
        if idx == len(env.requests):
            return answer()
        return json.dumps({"swarm_tool": env.requests[idx]})

    monkeypatch.setattr(registry, "exchange", api)

    async def invoke(sid, **kw):
        if sid == 9:
            return await registry.turn(env.hub, sid, **kw)
        return await env.invoke(sid=sid, **kw)

    env.engine.invoke = invoke
    return env


@pytest.mark.parametrize("write,network", [(False, False), (True, False), (True, True)])
def test_approved_text_mission(team, tmp_path, write, network):
    file = tmp_path / "demo.py"
    file.write_text("n = 1")
    team.requests = [
        {"action": "read", "path": "demo.py"},
        {"action": "search", "query": "Python"},
        {"action": "write", "path": "demo.py", "content": "n = 2"},
    ]

    async def run():
        s = await submit(
            team,
            "Actualiza demo.py",
            agent_id=9,
            allow_write=write,
            allow_network=network,
        )
        assert s["state"] == "WAITING_APPROVAL", s.get("error")
        assert s["leader_id"] == 9 and not team.actions and not team.web
        assert file.read_text() == "n = 1"
        final = await submit(team, "Apruebo", **version(s))
        assert final["state"] == "COMPLETED", final.get("error")
        assert team.actions[0]["text"] == "n = 1"
        assert bool(team.web) == network
        assert ("error" in team.actions[1]) != network
        assert ("saved" in team.actions[2]) == write
        assert file.read_text() == ("n = 2" if write else "n = 1")
        if write:
            assert final["verified"]["ok"]
            await team.engine.rollback(
                team.project, "main", s["plan"]["plan_id"], s["revision"]
            )
            assert file.read_text() == "n = 1"

    asyncio.run(run())


def test_account_change_invalidates_authorization(team):
    async def run():
        s = await submit(team, "Revisa documentos", agent_id=9)
        team.agent["revision"] += 1
        with pytest.raises(HTTPException, match="cuenta"):
            await submit(team, "Apruebo", **version(s))
        assert not team.actions

    asyncio.run(run())


def test_automatic_worker_opt_in(team, tmp_path):
    team.requests = [{"action": "write", "path": "otro.py", "content": "value = 2"}]

    async def run():
        assert await registry.candidates(team.hub, None) == {}
        team.agent["missions"] = True
        team.tasks = [task("update", registry.label(team.agent))]
        s = await submit(team, "Crea otro.py", allow_write=True)
        assert s["leader_id"] != 9 and s["state"] == "WAITING_APPROVAL"
        assert not (tmp_path / "otro.py").exists()
        done = await submit(team, "Apruebo", **version(s))
        assert done["verified"]["ok"]
        assert (tmp_path / "otro.py").read_text() == "value = 2"

    asyncio.run(run())


@pytest.mark.parametrize(
    "provider",
    ["codex", "claude", "opencode", "openai", "openrouter", "lmstudio", "ollama-local"],
)
def test_all_worker_adapters(team, tmp_path, monkeypatch, provider):
    team.agent["connector"] = provider
    team.requests = [{"action": "open", "url": "https://example.org/"}]
    team.hub.agent_root = tmp_path / "settings"
    if provider in registry.CLOUD:
        registry.store_key(team.hub, 9, "fake")
    invoke = AsyncMock(return_value=answer())
    monkeypatch.setattr(hierarchy_provider, "invoke", invoke)
    monkeypatch.setattr(chat_access, "claude_turn", invoke)
    kw = {
        "payload": '{"instruction":"consulta"}',
        "system": "prueba",
        "cwd": str(tmp_path),
        "worker": True,
        "allow_write": True,
        "allow_network": True,
        "images": [],
        "schema": {},
        "mission_files": [
            {
                "id": "abc",
                "name": "test.txt",
                "content": b"texto de prueba",
                "media_type": "text/plain",
            }
        ],
    }
    with pytest.raises(RuntimeError, match="autorización"):
        asyncio.run(registry.turn(team.hub, 9, **kw))
    assert asyncio.run(registry.turn(team.hub, 9, approved_account=1, **kw)) == answer()
    if provider in registry.CLI:
        args = invoke.call_args.kwargs
        assert args["allow_network"] and args["allow_write"] and args["worker"]
        if provider != "codex":
            assert "texto de prueba" in args["payload"]
        else:
            assert args["slot"]["sandbox"] == "workspace-write"
    else:
        assert team.web


def test_no_escape_from_approved_root(tmp_path):
    root = tmp_path / "stage"
    root.mkdir()
    (tmp_path / "private").write_text("keep")
    (root / "link").symlink_to(tmp_path)
    (root / "hard").hardlink_to(tmp_path / "private")
    for path in [
        "../private",
        "/etc/passwd",
        "link/private",
        "hard",
        ".env",
        "keys/private.key",
        ".git/config",
        ".config/something",
        "a/../../private",
    ]:
        for action in ("write", "read"):
            with pytest.raises((RuntimeError, OSError, ValueError)):
                agent_tools.file_action(
                    root, {"action": action, "path": path, "content": "no"}, True
                )
    assert (tmp_path / "private").read_text() == "keep"


def test_browser_in_chat_without_project_access(team):
    team.requests = [
        {"action": "search", "query": "ejemplo"},
        {"action": "read", "path": "demo.py"},
    ]
    asyncio.run(
        registry.turn(
            team.hub, 9, worker=False, web_chat=True, system="chat", payload="{}"
        )
    )
    assert len(team.web) == 1 and "error" in team.actions[1]


@pytest.mark.parametrize("network", [False, True])
@pytest.mark.parametrize("provider", ["claude", "opencode", "codex"])
def test_cli_browser_requires_network(team, tmp_path, monkeypatch, network, provider):
    import sys

    import opencode_ops

    team.agent["connector"] = provider
    path = tmp_path / "captured.json"
    script = tmp_path / "demo_cli"
    script.write_text(
        f"#!{sys.executable}\n"
        + """
from pathlib import Path
import json,sys,os
sys.stdin.read()
args=sys.argv
config=json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT","{}"))
Path(__file__).with_name("captured.json").write_text(json.dumps([args,config]))
if "-o" in args:
    Path(args[args.index("-o")+1]).write_text("ok")
else:
    print(json.dumps({"type":"text","part":{"text":"OK"}}))
"""
    )
    script.chmod(0o700)
    team.hub.agent_codex = str(script)
    monkeypatch.setattr(opencode_ops, "OPENCODE_BIN", str(script))
    monkeypatch.setattr(hierarchy_provider, "oc_terminal_available", lambda: True)
    monkeypatch.setattr(
        chat_access, "claude_status", AsyncMock(return_value={"connected": True})
    )
    run = AsyncMock(
        return_value=(
            0,
            json.dumps(
                {"type": "result", "structured_output": json.loads(answer())}
            ).encode(),
        )
    )
    monkeypatch.setattr(chat_access, "_run", run)
    asyncio.run(
        registry.turn(
            team.hub,
            9,
            approved_account=1,
            worker=True,
            allow_write=True,
            allow_network=network,
            cwd=str(tmp_path),
            images=[],
            schema=None,
            system="test",
            payload="{}",
        )
    )
    if provider == "claude":
        args = run.call_args.args[0]
        config = json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]
        assert "swarm_project" in config and ("eterweb" in config) == network
    else:
        args, config = json.loads(path.read_text())
        if provider == "codex":
            assert any("mcp_servers={eterweb" in a for a in args) == network
        else:
            assert (
                "workspace" in config["mcp"] and ("eterweb" in config["mcp"]) == network
            )


def test_automatic_agents_are_rechecked_after_restart(team):
    team.hub.agent_checks.clear()
    team.agent["missions"] = True
    assert 9 in asyncio.run(registry.candidates(team.hub, None))
    team.hub.check_personal.assert_awaited_once()
    team.agent["enabled"] = False
    assert not asyncio.run(registry.candidates(team.hub, None))
