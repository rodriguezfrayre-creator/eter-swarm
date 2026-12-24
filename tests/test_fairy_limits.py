import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

import fairy_control as fc
from fairy_jobs import Jobs


@pytest.fixture
def control(tmp_path, monkeypatch):
    hub = SimpleNamespace(
        config={'slots': [{'id': 4, 'provider': 'codex'}]},
        runtimes={4: SimpleNamespace(auth={'logged_in': True},
                                     status='idle', cooldown_until=0)},
        active_project=Mock(return_value={'id': 'p'}),
    )
    ctrl = fc.Control(hub, tmp_path, 'unused', Mock(), Mock(), Mock())
    ctrl.store = Jobs(tmp_path / 'jobs.sqlite')
    async def refresh():
        await asyncio.sleep(0)
    ctrl.refresh = AsyncMock(side_effect=refresh)
    monkeypatch.setattr(fc, 'live_quota', Mock(return_value={
        'primary_free': 100, 'secondary_free': 100}))
    return ctrl


@pytest.mark.parametrize('quota,reason', [
    ({'primary_free': 100, 'secondary_free': 9}, 'cuota baja'),
    ({'primary_free': 19, 'secondary_free': 100}, 'cuota baja'),
    (None, 'sin verificar'),
])
def test_reject_limits(control, quota, reason):
    fc.live_quota.return_value = quota
    assert control.roster()[0]['reason'] == reason
    with pytest.raises(HTTPException) as error:
        asyncio.run(control.submit('1', '2', '3', [4], 'read', 'hola', 'p'))
    assert error.value.status_code == 409
    assert control.store.list() == []


def test_ten_submissions_same_slot(control):
    async def submit_all():
        return await asyncio.gather(*(
            control.submit('1', '2', str(i), [4], 'read', 'hola', 'p')
            for i in range(10)), return_exceptions=True)

    results = asyncio.run(submit_all())
    assert sum(isinstance(r, list) for r in results) == 1
    rejected = [r for r in results if isinstance(r, HTTPException)]
    assert len(rejected) == 9
    assert all(r.status_code == 409 for r in rejected)
    jobs = control.store.pending()
    assert len(jobs) == 1
    assert jobs[0]['slot'] == 4 and jobs[0]['status'] == 'queued'
