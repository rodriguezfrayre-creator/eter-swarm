"""Native control responses, no external accounts or network."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

import chat_access
import claude_quota as quota
import server


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(quota, "_lock", asyncio.Lock())
    quota.clear()
    yield
    quota.clear()


def sample():
    return {
        "rate_limits_available": True,
        "rate_limits": {
            "five_hour": {
                "utilization": 28,
                "utilization_precise": 27.4,
                "resets_at": "2099-12-20T08:50:00+00:00",
            },
            "seven_day": {"utilization": 5, "resets_at": "2099-12-24T14:00:00+00:00"},
            "extra_usage": {"used_credits": 123456},
        },
        "session": "private",
    }


def reply():
    value = {
        "type": "control_response",
        "response": {
            "subtype": "success",
            "request_id": "get_usage",
            "response": sample(),
        },
    }
    return (
        0,
        b'{"type":"control_response","response":{"request_id":"initialize"}}\n'
        + json.dumps(value).encode(),
    )


def test_account_only():
    q = quota.parse(sample(), 1)
    assert q["primary_free"] == 72 and q["secondary_free"] == 95
    assert q["primary_resets_at"] < q["secondary_resets_at"]
    assert set(q) == {
        "available",
        "plan",
        "checked_at",
        "primary_free",
        "secondary_free",
        "primary_resets_at",
        "secondary_resets_at",
    }


@pytest.mark.parametrize("used", [-1, 105, True, "25", float("nan"), None])
def test_partial(used):
    data = sample()
    data["rate_limits"]["five_hour"] = {"utilization": used}
    q = quota.parse(data, 1)
    assert q["available"] and q["secondary_free"] == 95 and "primary_free" not in q


def test_reset_and_extremes():
    d = sample()
    d["rate_limits"]["five_hour"]["utilization"] = 100
    d["rate_limits"]["seven_day"]["utilization"] = 0
    q = quota.parse(d, 1)
    assert q["primary_free"] == 0 and q["secondary_free"] == 100
    assert "primary_free" not in quota.parse(d, q["primary_resets_at"])
    assert not quota.parse(d, q["secondary_resets_at"])["available"]


@pytest.mark.asyncio
async def test_one_probe_concurrent_no_user_turn():
    async def run(args, data, timeout):
        assert "--no-session-persistence" in args
        events = [json.loads(row) for row in data.splitlines()]
        assert {e["type"] for e in events} == {"control_request"}
        assert [e["request"]["subtype"] for e in events] == ["initialize", "get_usage"]
        await asyncio.sleep(0.01)
        return reply()

    probe = AsyncMock(side_effect=run)
    results = await asyncio.gather(*(quota.refresh(probe) for _ in range(5)))
    assert probe.await_count == 1 and all(q["primary_free"] == 72 for q in results)
    quota.clear()
    assert not quota.snapshot()["available"]


@pytest.mark.asyncio
async def test_no_false_values():
    for run in [
        AsyncMock(side_effect=TimeoutError),
        AsyncMock(return_value=(0, b"junk")),
        AsyncMock(return_value=(1, b"")),
    ]:
        quota.clear()
        assert await quota.refresh(run) == {"available": False}
        assert await quota.refresh(run) == {"available": False}
        assert run.await_count == 1


def test_dashboard_exposes_only_values(monkeypatch):
    monkeypatch.setattr(chat_access, "_last_status", None)
    run = AsyncMock(
        side_effect=[
            (0, b'{"loggedIn":true,"authMethod":"claude.ai"}'),
            reply(),
            (0, b'{"loggedIn":false}'),
        ]
    )
    monkeypatch.setattr(chat_access, "_run", run)
    monkeypatch.setattr(chat_access, "CLAUDE_BIN", "/bin/true")
    client = TestClient(server.app)
    status = client.get("/api/chat/claude/status").json()
    assert status["quota"]["secondary_free"] == 95 and "private" not in str(status)
    assert (
        client.get("/api/state").json()["external_units"][0]["quota"] == status["quota"]
    )
    assert not client.get("/api/chat/claude/status").json()["quota"]["available"]
    assert not quota.snapshot()["available"] and run.await_count == 3
