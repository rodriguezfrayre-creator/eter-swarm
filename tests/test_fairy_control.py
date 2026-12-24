import asyncio
import time
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from fairy_control import LIVE, Control, probe


@pytest.fixture
def ctrl(tmp_path, monkeypatch):
    slots=[{'id': i,'provider': 'codex','model': 'mock'} for i in [1,2,3,4,5]]
    runtimes={s['id']:NS(status='idle',auth={'logged_in':True},cooldown_until=0,run_id=None) for s in slots}
    hub=NS(config={'slots':slots},runtimes=runtimes,active_project=lambda:{'id':'demo','cwd':str(tmp_path)},
           dispatch_slot=AsyncMock(return_value={'run_id':'run-test'}),stop_slot=AsyncMock())
    profile=lambda i:tmp_path/str(i)
    c=Control(hub,tmp_path,'',profile,lambda *_:{},lambda:False)
    for sid in range(1,6):
        monkeypatch.setitem(LIVE,str(profile(sid)),{'primary_free': 0 if sid==3 else 90,'secondary_free': 99,'checked': time.time()})
    c.last=time.time()
    c.start()
    return c


def send(c,key='1',ids=None,mode='read',proj='demo'):
    return asyncio.run(c.submit('123','345',key,ids or [],mode,'Revisar documentación',proj))[0]


def test_recovery_dedup_and_privacy(ctrl):
    job=send(ctrl)
    assert job['id']==send(ctrl)['id']
    assert job['slot']==4
    asyncio.run(ctrl.tick())
    r=ctrl.hub.runtimes[4]
    r.status='running'
    r.run_id='run-test'
    r.last_message=''
    ctrl.start()
    asyncio.run(ctrl.tick())
    ctrl.hub.dispatch_slot.assert_awaited_once()
    kw=ctrl.hub.dispatch_slot.await_args.kwargs
    assert kw['sandbox']=='read-only' and not kw['allow_failover']
    r.status='done'; r.last_message='contenido privado'
    asyncio.run(ctrl.tick())
    assert ctrl.store.get(job['id'])['result']=='contenido privado'
    assert 'contenido privado' not in str(ctrl.overview())
    assert 'Revisar documentación' not in str(ctrl.overview())
    assert not ctrl.store.list('999')


def test_guardrails(ctrl):
    for ids in ([3],[6],[5,4,1],[1,1]):
        with pytest.raises(HTTPException):send(ctrl,ids=ids)
    with pytest.raises(HTTPException):send(ctrl,proj='different')
    send(ctrl,ids=[1,4])
    with pytest.raises(HTTPException):send(ctrl,'2',[2])
    assert len(ctrl.store.pending())==2


def test_work_is_exclusive_and_cancel_cannot_stop_another_run(ctrl):
    j=send(ctrl,ids=[4],mode='write')
    with pytest.raises(HTTPException):send(ctrl,'2',[2])
    asyncio.run(ctrl.tick())
    assert ctrl.hub.dispatch_slot.await_args.kwargs['sandbox']=='workspace-write'
    rt=ctrl.hub.runtimes[4];rt.run_id='another';rt.status='running'
    for owner in ['123','999']:
        with pytest.raises(HTTPException):asyncio.run(ctrl.cancel(owner,j['id']))
    ctrl.hub.stop_slot.assert_not_awaited()
    rt.run_id='run-test'
    asyncio.run(ctrl.cancel('123',j['id']))
    ctrl.hub.stop_slot.assert_awaited_once_with(4)


def test_change_project_never_runs_old_order(ctrl):
    j=send(ctrl)
    ctrl.hub.active_project=lambda:{'id':'other'}
    asyncio.run(ctrl.tick())
    ctrl.hub.dispatch_slot.assert_not_awaited()
    assert ctrl.store.get(j['id'])['status']=='error'


def test_disconnected_cli_is_unknown_not_full(tmp_path):
    assert probe(1,tmp_path,'/missing/binary') is None


def test_recover_id_from_completed_run_without_replaying(ctrl, monkeypatch):
    import sqlite3
    job=send(ctrl)
    ctrl.store.update(job['id'],'queued',status='running')
    with sqlite3.connect(ctrl.root/'swarm.db') as db:
        db.execute('CREATE TABLE runs (mission_id, run_id, slot_id, project_id, status, last_message)')
        db.execute("INSERT INTO runs VALUES (?, 'completed',4,'demo','done','OK')",('fairy-'+job['id'],))
    now=time.time()
    monkeypatch.setattr(time,'time',lambda:now+25)
    ctrl.start()
    asyncio.run(ctrl.tick())
    asyncio.run(ctrl.tick())
    assert ctrl.store.get(job['id'])['result']=='OK'
    ctrl.hub.dispatch_slot.assert_not_awaited()


def test_missing_run_gets_grace_period_and_no_retry(ctrl,monkeypatch):
    import sqlite3
    job=send(ctrl)
    ctrl.store.update(job['id'],'queued',status='running',run_id='missing')
    with sqlite3.connect(ctrl.root/'swarm.db') as db:
        db.execute('CREATE TABLE runs (run_id, slot_id, status, last_message)')
    asyncio.run(ctrl.tick())
    assert ctrl.store.get(job['id'])['status']=='running'
    now=time.time()
    monkeypatch.setattr(time,'time',lambda:now+65)
    asyncio.run(ctrl.tick())
    assert ctrl.store.get(job['id'])['status']=='error'
    ctrl.hub.dispatch_slot.assert_not_awaited()


@pytest.mark.parametrize('delayed_record', [False, True])
def test_absent_database_recovers_or_expires_without_dispatch(ctrl, monkeypatch, delayed_record):
    import sqlite3
    job=send(ctrl)
    ctrl.store.update(job['id'],'queued',status='running',run_id='delayed')
    now=time.time()
    monkeypatch.setattr(time,'time',lambda:now+30)
    asyncio.run(ctrl.tick())
    assert ctrl.store.get(job['id'])['status']=='running'
    assert not (ctrl.root/'swarm.db').exists()
    if delayed_record:
        with sqlite3.connect(ctrl.root/'swarm.db') as db:
            db.execute('CREATE TABLE runs (run_id, slot_id, status, last_message)')
            db.execute("INSERT INTO runs VALUES ('delayed',4,'done','synthetic result')")
    monkeypatch.setattr(time,'time',lambda:now+65)
    asyncio.run(ctrl.tick())
    result=ctrl.store.get(job['id'])
    assert result['status']==('done' if delayed_record else 'error')
    if delayed_record:
        assert result['result']=='synthetic result'
    asyncio.run(ctrl.tick())
    ctrl.hub.dispatch_slot.assert_not_awaited()
