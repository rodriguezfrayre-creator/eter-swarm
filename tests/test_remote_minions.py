import asyncio
import json
import shlex
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from test_remote_service import lab  # noqa: F401

import agent_registry
import chat_access
import hierarchy_provider
import remote_minions as minions
import remote_service as remote

PROPOSAL = {
    "status": "repair",
    "diagnosis": "El servicio no está activo.",
    "summary": "Reiniciar el servicio de ejemplo",
    "risks": ["La conexión del servicio se interrumpirá."],
    "steps": [
        {
            "title": "Reiniciar",
            "script": "systemctl restart demo.service",
            "expected": "Servicio reiniciado",
        },
        {
            "title": "Comprobar",
            "script": "systemctl status demo.service --no-pager",
            "expected": "active",
        },
    ],
    "verification": {
        "title": "Verificar servicio",
        "script": "systemctl is-active demo.service",
        "expected": "active",
    },
}


@pytest.fixture
def support(lab, monkeypatch):  # noqa: F811
    lab.hub.binding = "account-1"
    monkeypatch.setattr(
        minions, "ready", AsyncMock(side_effect=lambda *a: lab.hub.binding)
    )
    monkeypatch.setattr(minions, "fingerprint", lambda *a: lab.hub.binding)
    lab.propose = AsyncMock(return_value=minions.Repair.model_validate(PROPOSAL))
    lab.evaluate = AsyncMock(
        return_value=minions.Evaluation(
            status="resolved", summary="El servicio respondió active."
        )
    )
    monkeypatch.setattr(minions, "propose", lab.propose)
    monkeypatch.setattr(minions, "evaluate", lab.evaluate)
    c = lab.client
    lab.host = c.post("/api/remote", json=lab.host).json()
    lab.route = f"/api/remote/{lab.host['id']}"
    return lab


def diagnose(e):
    initial = e.client.post(
        e.route + "/plan",
        json={"action": "diagnose", "agent_id": 8, "issue": "Servicio demo detenido"},
    )
    assert initial.is_success, initial.text
    assert not e.calls
    result = e.client.post(
        e.route + "/execute", json={"token": initial.json()["token"]}
    )
    assert result.is_success, result.text
    return result.json()


def test_two_approvals_and_exact_order(support):
    e = support
    d = diagnose(e)
    assert len(e.calls) == 1 and "systemctl restart" not in e.calls[0][-1]
    assert d["proposal"] == PROPOSAL
    assert e.propose.await_args.args[2:4] == ("linux", "Servicio demo detenido")
    token = d["repair_token"]
    wrong = e.client.post(
        e.route + "/execute", json={"token": token}, headers={"X-Test": "other"}
    )
    assert wrong.status_code == 409 and len(e.calls) == 1
    outcome = e.client.post(e.route + "/execute", json={"token": token}).json()
    assert outcome["execution_status"] == "completed"
    assert outcome["evaluation"]["status"] == "resolved"
    assert [shlex.split(x[-1])[2] for x in e.calls[1:]] == [
        s["script"] for s in PROPOSAL["steps"]
    ] + [PROPOSAL["verification"]["script"]]
    assert e.client.post(e.route + "/execute", json={"token": token}).status_code == 409
    assert len(e.calls) == 4


def test_repair_stops_without_retry_or_later_steps(support, monkeypatch):
    e = support
    d = diagnose(e)

    async def fail(args):
        e.calls.append(args)
        return {
            "exit_code": 1,
            "stdout": "",
            "stderr": "denied",
            "timed_out": False,
            "truncated": False,
            "notice": "",
        }

    monkeypatch.setattr(remote, "run", fail)
    result = e.client.post(
        e.route + "/execute", json={"token": d["repair_token"]}
    ).json()
    assert result["execution_status"] == "stopped"
    assert len(e.calls) == 2 and len(result["results"]) == 1
    assert result["evaluation"]["status"] == "uncertain"


def test_changed_account_rejects_pending_repair(support):
    e = support
    d = diagnose(e)
    e.hub.binding = "different-account"
    assert (
        e.client.post(
            e.route + "/execute", json={"token": d["repair_token"]}
        ).status_code
        == 409
    )
    assert len(e.calls) == 1


def test_no_change_or_bad_inference_never_grants_execution(support):
    e = support
    e.propose.side_effect = ValueError("invalid output")
    d = diagnose(e)
    assert d["analysis_error"] and "repair_token" not in d
    assert len(e.calls) == 1


def test_failed_diagnostic_is_not_sent_to_model(support, monkeypatch):
    e = support

    async def fail(args):
        e.calls.append(args)
        return {
            "exit_code": 255,
            "stdout": "",
            "stderr": "not connected",
            "timed_out": False,
            "truncated": False,
        }

    monkeypatch.setattr(remote, "run", fail)
    d = diagnose(e)
    assert "repair_token" not in d and d["analysis_error"]
    e.propose.assert_not_awaited()


def test_analysis_failure_after_execution_keeps_results(support):
    e = support
    d = diagnose(e)
    e.evaluate.side_effect = RuntimeError("provider failed")
    result = e.client.post(
        e.route + "/execute", json={"token": d["repair_token"]}
    ).json()
    assert len(result["results"]) == 3 and result["execution_status"] == "completed"
    assert "analysis_error" in result and len(e.calls) == 4


def test_changed_account_during_inference_discards_plan(support):
    e = support

    async def propose(*args):
        e.hub.binding = "changed"
        return minions.Repair.model_validate(PROPOSAL)

    e.propose.side_effect = propose
    d = diagnose(e)
    assert "repair_token" not in d and d["analysis_error"]


@pytest.mark.parametrize(
    "provider",
    ["codex", "claude", "opencode", "openai", "openrouter", "lmstudio", "ollama-local"],
)
def test_all_providers_reason_without_ssh_or_tools(monkeypatch, tmp_path, provider):
    slot = {
        "id": 9,
        "name": "Demo",
        "role": "Soporte",
        "model": "demo",
        "connector": provider,
        "code": "UNIT-09",
        "enabled": True,
        "revision": 1,
        "handle": "demo",
    }
    hub = SimpleNamespace(
        config={"agents": [slot]},
        agent_root=tmp_path / "private",
        agent_codex="codex",
        agent_profile=lambda sid: tmp_path / "profile",
        coordinator=SimpleNamespace(locks={}),
    )
    if provider in agent_registry.CLOUD:
        agent_registry.store_key(hub, 9, "secret-for-test")
    invoke = AsyncMock(return_value=json.dumps(PROPOSAL))
    monkeypatch.setattr(hierarchy_provider, "invoke", invoke)
    monkeypatch.setattr(chat_access, "claude_turn", invoke)
    calls = []

    def exchange(*args):
        calls.append(args)
        return json.dumps(PROPOSAL)

    monkeypatch.setattr(agent_registry, "exchange", exchange)
    result = asyncio.run(
        minions.propose(
            hub,
            9,
            "linux",
            "problema",
            {
                "exit_code": 0,
                "stdout": "untrusted output",
                "stderr": "",
                "identity": "DO NOT SEND",
                "host": "DO NOT SEND",
            },
        )
    )
    assert result.summary == PROPOSAL["summary"]
    if provider in agent_registry.HTTP:
        messages = calls[0][3]
        assert len(messages) == 2 and "untrusted output" in messages[1]["content"]
        assert "DO NOT SEND" not in json.dumps(messages)
    else:
        opts = invoke.call_args.kwargs
        assert (
            not opts["worker"]
            and not opts["allow_write"]
            and not opts["allow_network"]
            and not opts["web_chat"]
        )
        assert opts["cwd"] == "" and opts["images"] == []
        assert "DO NOT SEND" not in opts["payload"]
    assert not hub.coordinator.locks[9].locked()


@pytest.mark.parametrize(
    "change",
    [
        {"steps": []},
        {"verification": None},
        {"status": "no_change"},
        {"steps": [{"title": "x", "script": "abc\x00def", "expected": "x"}]},
    ],
)
def test_invalid_model_plan_is_rejected(change):
    with pytest.raises(ValidationError):
        minions.Repair.model_validate({**PROPOSAL, **change})


@pytest.mark.parametrize("status", ["no_change", "needs_information"])
def test_nonrepair_analysis_has_no_executable_grant(support, status):
    e = support
    e.propose.return_value = minions.Repair.model_validate(
        {**PROPOSAL, "status": status, "steps": [], "verification": None}
    )
    d = diagnose(e)
    assert d["proposal"]["status"] == status and "repair_token" not in d
    assert len(e.calls) == 1


def test_lost_ssh_confirmation_preserves_partial_results(support, monkeypatch):
    e = support
    d = diagnose(e)

    async def lost(args):
        e.calls.append(args)
        raise TimeoutError

    monkeypatch.setattr(remote, "run", lost)
    result = e.client.post(
        e.route + "/execute", json={"token": d["repair_token"]}
    ).json()
    assert result["execution_status"] == "stopped"
    assert result["results"][0]["timed_out"]
    assert result["evaluation"]["status"] == "uncertain"
    assert len(e.calls) == 2


def test_simulated_ssh_process_writes_only_after_repair_approval(
    support, tmp_path, monkeypatch
):
    import sys

    e = support
    target = tmp_path / "service-state"
    script = tmp_path / "ssh-stub"
    script.write_text(
        f"#!{sys.executable}\nimport subprocess,sys\nsys.exit(subprocess.run(sys.argv[-1],shell=True).returncode)\n"
    )
    script.chmod(0o700)
    monkeypatch.setattr(remote, "SSH", str(script))
    repair = minions.Repair.model_validate(
        {
            **PROPOSAL,
            "steps": [
                {
                    "title": "Cambiar estado de prueba",
                    "script": f"printf active > {shlex.quote(str(target))}",
                    "expected": "Archivo de prueba actualizado",
                }
            ],
            "verification": {
                "title": "Leer estado",
                "script": f"cat {shlex.quote(str(target))}",
                "expected": "active",
            },
        }
    )
    e.propose.return_value = repair
    diagnostic = diagnose(e)
    assert not target.exists()
    from test_remote_service import RUN

    monkeypatch.setattr(remote, "run", RUN)
    result = e.client.post(
        e.route + "/execute", json={"token": diagnostic["repair_token"]}
    ).json()
    assert target.read_text() == "active"
    assert result["results"][-1]["stdout"] == "active"
    assert result["execution_status"] == "completed"


def test_changed_account_during_ssh_does_not_receive_diagnostic(support, monkeypatch):
    e = support

    async def changed(args):
        e.calls.append(args)
        e.hub.binding = "new-account"
        return {
            "exit_code": 0,
            "stdout": "private evidence",
            "stderr": "",
            "timed_out": False,
            "truncated": False,
        }

    monkeypatch.setattr(remote, "run", changed)
    d = diagnose(e)
    assert d["analysis_error"] and "repair_token" not in d
    e.propose.assert_not_awaited()
