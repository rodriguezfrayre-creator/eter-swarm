import asyncio
import base64
import json
import shlex
import sys
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

import remote_service as remote

RUN = remote.run


@pytest.fixture
def lab(monkeypatch, tmp_path):
    host = remote.Host(
        name="Taller", host="pc-taller", user="tecnico", system="linux"
    ).model_dump()
    hub = SimpleNamespace(config={})
    stored = []
    app = FastAPI()
    remote.register(
        app,
        hub,
        stored.append,
        lambda request: request.headers.get("X-Test", "session-a"),
    )
    calls = []

    async def run(args):
        calls.append(args)
        return {
            "exit_code": 0,
            "stdout": "diagnóstico",
            "stderr": "",
            "truncated": False,
            "timed_out": False,
            "notice": "",
        }

    monkeypatch.setattr(remote, "run", run)
    return SimpleNamespace(
        client=TestClient(app), host=host, hub=hub, calls=calls, stored=stored
    )


@pytest.mark.parametrize("system", ["linux", "windows"])
def test_plan_approval_is_host_and_browser_bound(lab, system):
    c = lab.client
    h = c.post("/api/remote", json={**lab.host, "system": system}).json()
    p = c.post(f"/api/remote/{h['id']}/plan", json={"action": "diagnose"}).json()
    assert not lab.calls
    assert "StrictHostKeyChecking=ask" in p["login_command"]
    path = f"/api/remote/{h['id']}/execute"
    assert (
        c.post(
            path, json={"token": p["token"]}, headers={"X-Test": "other"}
        ).status_code
        == 409
    )
    second = c.post("/api/remote", json={**lab.host, "name": "Other"}).json()
    assert (
        c.post(
            f"/api/remote/{second['id']}/execute", json={"token": p["token"]}
        ).status_code
        == 409
    )
    result = c.post(path, json={"token": p["token"]})
    assert result.json()["stdout"] == "diagnóstico"
    args = lab.calls[0]
    assert "BatchMode=yes" in args and "StrictHostKeyChecking=yes" in args
    if system == "windows":
        encoded = args[-1].split()[-1]
        assert base64.b64decode(encoded).decode("utf-16-le") == p["script"]
    else:
        assert shlex.split(args[-1]) == ["sh", "-c", p["script"]]
    assert c.post(path, json={"token": p["token"]}).status_code == 409
    assert len(lab.calls) == 1


def test_custom_script_preserved_without_local_shell(lab):
    h = lab.client.post("/api/remote", json=lab.host).json()
    script = "printf '%s' \"$(hostname)\"; echo '; $HOME'"
    p = lab.client.post(
        f"/api/remote/{h['id']}/plan", json={"action": "command", "script": script}
    ).json()
    assert p["script"] == script
    assert not lab.calls
    lab.client.post(f"/api/remote/{h['id']}/execute", json={"token": p["token"]})
    assert shlex.split(lab.calls[0][-1]) == ["sh", "-c", script]


def test_deleted_host_and_expiration(lab, monkeypatch):
    c = lab.client
    h = c.post("/api/remote", json=lab.host).json()
    p = c.post(f"/api/remote/{h['id']}/plan", json={}).json()
    monkeypatch.setattr(remote.time, "monotonic", lambda: 10**15)
    assert (
        c.post(f"/api/remote/{h['id']}/execute", json={"token": p["token"]}).status_code
        == 409
    )
    assert c.delete(f"/api/remote/{h['id']}").is_success
    assert not c.get("/api/remote").json()["hosts"]
    assert not lab.calls


@pytest.mark.parametrize(
    "field,value",
    [
        ("host", "-oProxyCommand=bad"),
        ("host", "a;id"),
        ("host", "a\nHost *"),
        ("user", "u@h"),
        ("user", "-o"),
        ("port", True),
        ("port", 0),
        ("system", "other"),
        ("identity", "bad\nfile"),
    ],
)
def test_reject_command_options(lab, field, value):
    with pytest.raises(ValidationError):
        remote.Host(**{**lab.host, field: value})


def test_runner_bounds_output_and_timeout(tmp_path):
    script = tmp_path / "test.py"
    script.write_text(
        "import sys,time\nprint('x'*200000,flush=True)\nprint('e'*200000,file=sys.stderr,flush=True)\ntime.sleep(15)"
    )
    result = asyncio.run(remote.run([sys.executable, str(script)], timeout=0.3))
    assert result["timed_out"] and result["truncated"]
    assert len(result["stdout"]) == remote.LIMIT
    assert len(result["stderr"]) == remote.LIMIT
    assert result["notice"] and result["exit_code"] != 0


def test_actual_ssh_argv_without_network(monkeypatch, tmp_path, lab):
    cli = tmp_path / "ssh-test"
    out = tmp_path / "record"
    cli.write_text(
        f"#!{sys.executable}\nimport sys,json\nfrom pathlib import Path\nPath({str(out)!r}).write_text(json.dumps(sys.argv))\nprint('OK')\n"
    )
    cli.chmod(0o700)
    monkeypatch.setattr(remote, "SSH", str(cli))
    args = remote.command(lab.host, "printf test")
    result = asyncio.run(RUN(args))
    assert result["stdout"].strip() == "OK" and result["exit_code"] == 0
    saved = json.loads(out.read_text())
    assert saved[1:] == args[1:]
