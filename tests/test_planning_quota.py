"""The mission roster respects the weekly floor and existing session reserve."""
import asyncio
from unittest.mock import AsyncMock

import pytest
import server


@pytest.mark.parametrize('weekly,session,expected', [
    (None, 86, False), (39, 86, False), (50, 86, False),
    (50.1, 86, True), (76, 86, True), (76, 30, False), (76, 31, True),
])
def test_mission_roster_weekly_floor(monkeypatch, weekly, session, expected):
    hub = server.SwarmHub.__new__(server.SwarmHub)
    hub.config = {'slots': [{'id': 5, 'provider': 'codex', 'code': 'UNIT-05',
                            'name': 'Bangboo', 'role': 'Ops', 'sandbox': 'workspace-write'}]}
    hub.runtimes = {5: server.SlotRuntime(slot_id=5, auth={'logged_in': True})}
    monkeypatch.setattr(server.fairy_ops, 'refresh', AsyncMock())
    monkeypatch.setattr(server, 'read_slot_quota', lambda *_: {
        'available': True, 'primary_free': session, 'secondary_free': weekly,
    })
    assert (5 in asyncio.run(hub.hierarchy_roster())) is expected
