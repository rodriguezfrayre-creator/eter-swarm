"""Exercise an executable stub, including stdin, sandbox flags and cancellation."""
import asyncio
import json
import os
import sys
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

import hierarchy_provider as provider


@pytest.fixture
def options(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    project = tmp_path / "workspace"
    project.mkdir()
    script = tmp_path / "cli"
    script.write_text(f"#!{sys.executable}\n" + """
import json, os, sys, time
from pathlib import Path
args = sys.argv[1:]
def value(option):
    return args[args.index(option) + 1]
payload = sys.stdin.read()
profile = Path(os.environ["CODEX_HOME"])
(profile / "call.json").write_text(json.dumps(dict(
    cwd=os.getcwd(), args=args, payload=payload,
    schema=json.loads(Path(value("--output-schema")).read_text()) if "--output-schema" in args else None,
    thread=os.environ.get("CODEX_THREAD_ID")
)))
if payload.startswith("{"):
    data = json.loads(payload)
    if data.get("attachments"):
        (profile / "attachments.json").write_text(json.dumps({
            ref["name"]: Path(ref["path"]).read_bytes().hex()
            for ref in data["attachments"]
        }))
print("internal-log", file=sys.stderr)
if payload == "sleep":
    (profile / "pid").write_text(str(os.getpid()))
    time.sleep(30)
if payload == "fail":
    sys.exit(1)
if payload != "empty":
    Path(value("-o")).write_text('  {"n":7}  ')
""")
    script.chmod(0o700)
    return {"slot": {"_bin": str(script), "_profile": str(profile),
                      "sandbox": "workspace-write", "model": "demo", "effort": "medium"},
                "system": 'instrucción\n"específica"', "payload": "una petición privada",
                "schema": {"type": "object"}, "cwd": str(project), "worker": False, "allow_write": True,
                "images": ["example.png"]}


@pytest.mark.parametrize(("worker", "write", "sandbox", "expected"), [
    (False, True, "workspace-write", "read-only"),
    (True, True, "workspace-write", "workspace-write"),
    (True, False, "workspace-write", "read-only"),
    (True, True, "read-only", "read-only"),
])
def test_isolated_invocation(options, worker, write, sandbox, expected, monkeypatch, capfd):
    monkeypatch.setenv("CODEX_THREAD_ID", "unrelated-chat")
    kit = Path(options["cwd"]) / "tools fixture"
    (kit / "node_modules/.bin").mkdir(parents=True)
    monkeypatch.setattr(provider.worker_tools, "TOOL_HOME", kit)
    options.update(worker=worker, allow_write=write)
    options["slot"]["sandbox"] = sandbox
    assert asyncio.run(provider.invoke(**options)) == '{"n":7}'
    assert "internal-log" not in capfd.readouterr().err
    call = json.loads((Path(options["slot"]["_profile"]) / "call.json").read_text())
    args = call["args"]
    assert args[0] == "exec" and args[-1] == "-"
    assert "resume" not in args and call["thread"] is None
    assert args[args.index("-s") + 1] == expected
    assert args[args.index("-C") + 1] == call["cwd"]
    assert call["payload"] == options["payload"] and call["payload"] not in args
    assert call["schema"] == options["schema"]
    assert "developer_instructions=" + json.dumps(options["system"], ensure_ascii=False) in args
    assert {"--ephemeral", "--ignore-user-config", "project_doc_max_bytes=0", "web_search=\"disabled\""} <= set(args)
    assert not Path(args[args.index("-o") + 1]).parent.exists()
    injected = [arg for arg in args if arg.startswith("shell_environment_policy.set.")]
    if worker:
        assert any(arg.startswith("shell_environment_policy.set.PATH=") and
                   str(kit / "node_modules/.bin") in arg for arg in injected)
        assert "shell_environment_policy.set.PLAYWRIGHT_BROWSERS_PATH=" + json.dumps(str(kit / "browsers")) in injected
        assert call["cwd"] == options["cwd"]
        assert "-i" not in args
    else:
        assert not injected
        assert call["cwd"] != options["cwd"]
        assert {"shell_tool", "unified_exec", "-i", "example.png"} <= set(args)


@pytest.mark.parametrize("payload", ["empty", "fail"])
def test_no_internal_details(options, payload):
    options.update(payload=payload, schema=None)
    with pytest.raises(RuntimeError) as exc:
        asyncio.run(provider.invoke(**options))
    assert "internal-log" not in str(exc.value)
    assert options["cwd"] not in str(exc.value)


@pytest.mark.parametrize("timeout", [False, True])
def test_closes_process_on_timeout_or_cancel(options, monkeypatch, timeout):
    options.update(payload="sleep")
    marker = Path(options["slot"]["_profile"]) / "pid"
    if timeout:
        monkeypatch.setattr(provider, "THINK_TIMEOUT", 1)

    async def exercise():
        task = asyncio.create_task(provider.invoke(**options))
        async with asyncio.timeout(4):
            while not marker.exists() and not task.done():
                await asyncio.sleep(0.01)
            if timeout:
                with pytest.raises(RuntimeError, match="tiempo"):
                    await task
            else:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            with pytest.raises(ProcessLookupError):
                os.kill(int(marker.read_text()), 0)

    asyncio.run(exercise())


def test_worker_reads_intact_mission_files_from_payload(options):
    zipped = BytesIO()
    with ZipFile(zipped, "w") as archive:
        archive.writestr("nested/entry.txt", "Contenido del ZIP")
    files = {"demo.zip": zipped.getvalue(), "demo.txt": "Línea de texto\r\n".encode()}
    options.update(worker=True, allow_write=False, payload='{"instruction":"Lee los adjuntos"}',
                   mission_files=[
                       {"id": f"internal-{name}", "name": name, "mission_id": "plan-123",
                            "media_type": mime, "content": files[name]}
                       for name, mime in (("demo.zip", "application/zip"), ("demo.txt", "text/plain"))
                   ])
    assert asyncio.run(provider.invoke(**options)) == '{"n":7}'
    profile = Path(options["slot"]["_profile"])
    assert json.loads((profile / "attachments.json").read_text()) == {
        name: content.hex() for name, content in files.items()
    }
    payload = json.loads(json.loads((profile / "call.json").read_text())["payload"])
    assert {ref["mission_id"] for ref in payload["attachments"]} == {"plan-123"}
    assert all(not Path(ref["path"]).exists() for ref in payload["attachments"])


@pytest.mark.parametrize("worker,write,mode,expected", [
    (True, True, "workspace-write", True),
    (True, False, "workspace-write", False),
    (False, True, "workspace-write", False),
    (True, True, "read-only", False),
])
def test_network_requires_approved_editable_worker(options, worker, write, mode, expected):
    options.update(worker=worker, allow_write=write, allow_network=True)
    options["slot"]["sandbox"] = mode
    asyncio.run(provider.invoke(**options))
    args = json.loads((Path(options["slot"]["_profile"]) / "call.json").read_text())["args"]
    assert ("sandbox_workspace_write.network_access=true" in args) is expected


def test_opencode_only_edits_project_files():
    for writable in [True, False]:
        permissions = provider.oc_permissions(writable)
        assert permissions["*"] == permissions["external_directory"] == "deny"
        assert permissions.get("bash", "deny") == "deny"
        assert (permissions.get("edit") == "allow") is writable
    result = json.dumps({"type": "text", "part": {"text": '```json\n{"x":1}\n```'}})
    assert provider.oc_response(result, "UNIT-07") == '{"x":1}'
    with pytest.raises(RuntimeError, match="cuota") as error:
        provider.oc_response('{"type":"error","error":{"message":"usage limit private info"}}', "UNIT-07")
    assert "private info" not in str(error.value)


@pytest.mark.parametrize("started", [True, False])
def test_capacity_only_before_any_work(options, monkeypatch, started):
    monkeypatch.setattr(provider, "POLL_SECONDS", 0.03)
    cli = Path(options["slot"]["_bin"])
    events = [{"type": "thread.started"}, {"type": "turn.started"}]
    if started:
        events.append({"type": "item.started", "item": {"type": "command_execution"}})
    events.append({"type": "error", "message": "Reconnecting. Selected model is at capacity."})
    lines = "\n".join(json.dumps(item) for item in events)
    warning = '2026-12-17T12:48:53Z  WARN codex_core::responses_retry: retrying response stream delay=371s error_kind="server_overloaded"'
    lines = lines.replace('{"type": "error"', warning + '\n{"type": "error"')
    cli.write_text(f"#!{sys.executable}\nimport sys,time\nsys.stdin.read()\n"
                   f"print({lines!r}, flush=True)\ntime.sleep({0.1 if started else 8})\nsys.exit(1)\n")
    options.update(worker=True, images=[])
    with pytest.raises(RuntimeError, match="saturad") as exc:
        asyncio.run(asyncio.wait_for(provider.invoke(**options), 2))
    assert isinstance(exc.value, provider.CapacityBeforeStart) is (not started)


def test_silent_cli_exits_before_long_worker_deadline(options, monkeypatch):
    monkeypatch.setattr(provider, "POLL_SECONDS", 0.03)
    monkeypatch.setattr(provider, "START_TIMEOUT", 0.12)
    cli = Path(options["slot"]["_bin"])
    cli.write_text(f"#!{sys.executable}\nimport sys,time\nsys.stdin.read()\ntime.sleep(8)\n")
    options.update(worker=True, images=[])
    with pytest.raises(RuntimeError, match="Sin respuesta inicial"):
        asyncio.run(asyncio.wait_for(provider.invoke(**options), 2))


@pytest.mark.parametrize("case", ["auto", "explicit", "quota", "timeout"])
def test_auto_fallback_keeps_approved_scope_and_slot(case, monkeypatch):
    from unittest.mock import AsyncMock

    import server

    slot = {"id": 3, "code": "Silver", "provider": "codex",
            "model": "chosen" if case == "explicit" else "", "sandbox": "workspace-write"}
    models = [{"slug": "first"}, {"slug": "gpt-6-luna"}]
    monkeypatch.setattr(server, "read_slot_models", lambda _: models)
    monkeypatch.setattr(server, "supervisor_recommend", lambda *a, **kw: {"model":"first", "effort":"low"})
    monkeypatch.setattr(server.hub, "get_slot_cfg", lambda sid: slot)
    roster = AsyncMock(side_effect=[{3:"Silver"}, {} if case == "quota" else {3:"Silver"}])
    monkeypatch.setattr(server.hub, "hierarchy_roster", roster)
    failure = RuntimeError("tiempo") if case == "timeout" else provider.CapacityBeforeStart("capacidad")
    invoke = AsyncMock(side_effect=[failure, "ok"])
    monkeypatch.setattr(provider, "invoke", invoke)
    opts = {"worker": True, "allow_write": True, "allow_network": False, "payload": "same"}
    if case == "auto":
        assert asyncio.run(server.hub.hierarchy_turn(3, **opts)) == "ok"
        calls = [c.kwargs for c in invoke.await_args_list]
        assert [c["slot"]["model"] for c in calls] == ["first", "gpt-6-luna"]
        for call in calls:
            assert call["slot"]["id"] == 3
            assert all(call[k] == v for k, v in opts.items())
    else:
        with pytest.raises(RuntimeError):
            asyncio.run(server.hub.hierarchy_turn(3, **opts))
        assert invoke.await_count == 1


def test_codex_output_schema_strips_root_anyof(options):
    import hierarchy_contracts

    options["schema"] = hierarchy_contracts.Result.model_json_schema()
    assert "anyOf" in options["schema"]
    assert asyncio.run(provider.invoke(**options)) == '{"n":7}'
    call = json.loads((Path(options["slot"]["_profile"]) / "call.json").read_text())
    sent = call["schema"]
    assert sent["type"] == "object"
    assert "anyOf" not in sent
    assert sent["additionalProperties"] is False
    assert set(sent["required"]) == {"status", "summary", "output", "error_detail"}


def test_failure_classifies_invalid_json_schema():
    err = provider.failure("UNIT-03", '{"code":"invalid_json_schema","message":"Invalid schema for response_format"}')
    assert "esquema de respuesta incompatible" in str(err)
    assert "sesión" not in str(err).lower()
    assert "cuota" not in str(err).lower()
