import asyncio
import os

import pytest

import server


@pytest.mark.parametrize('owner', [None, '', 'invalid', '-1', '99999999999999999999', 'current'])
def test_worker_lock_liveness_and_cleanup(tmp_path, monkeypatch, owner):
    lock = tmp_path / 'recipe.lock'
    monkeypatch.setattr(server, 'RECIPE_WORKER_LOCK', lock)
    if owner is not None:
        lock.write_text(str(os.getpid()) if owner == 'current' else owner)
    assert server.is_recipe_worker_busy() is (owner == 'current')
    assert lock.exists() is (owner == 'current')


def make_hub():
    hub = server.SwarmHub.__new__(server.SwarmHub)
    hub.config = {'slots': [
        {'id': 1, 'provider': 'codex'},
        {'id': 6, 'provider': 'ollama'},
        {'id': 7, 'provider': 'opencode'},
    ]}
    hub.runtimes = {
        s['id']: server.SlotRuntime(slot_id=s['id'], auth={'logged_in': True})
        for s in hub.config['slots']
    }
    return hub


@pytest.mark.parametrize('busy,expected', [(True, None), (False, 7)])
def test_recipe_units_excluded_from_failover(monkeypatch, busy, expected):
    hub = make_hub()
    monkeypatch.setattr(server, 'is_recipe_worker_busy', lambda: busy)
    assert hub.find_failover_slot(1) == expected
    if busy:
        assert hub.find_failover_slot(7) == 1


@pytest.mark.parametrize('slot_id', [6, 7])
def test_other_projects_rejected_before_dispatch(monkeypatch, slot_id):
    hub = make_hub()
    monkeypatch.setattr(server, 'is_recipe_worker_busy', lambda: True)
    monkeypatch.setattr(hub, 'active_project', lambda: {'id': 'other'})
    with pytest.raises(server.HTTPException) as error:
        asyncio.run(hub.dispatch_slot(slot_id, 'task', '/tmp/other'))
    assert error.value.status_code == 409
    assert error.value.detail == 'Unidad dedicada a procesar/imprimir recetas en curso; espera a que quede libre.'
    assert hub.runtimes[slot_id].status == 'idle'


@pytest.mark.parametrize('slot_id,busy,cwd,project', [
    (1, True, '/tmp/other', 'other'),
    (7, False, '/tmp/other', 'other'),
    (7, True, '/tmp/whatsapp-recetas', 'other'),
    (7, True, '/tmp/other', 'whatsapp-recetas'),
])
def test_allowed_jobs_continue_past_recipe_guard(monkeypatch, slot_id, busy, cwd, project):
    hub = make_hub()
    monkeypatch.setattr(server, 'is_recipe_worker_busy', lambda: busy)
    monkeypatch.setattr(hub, 'active_project', lambda: {'id': project})

    class ReachedModelSelection(Exception):
        pass

    def model_selection(_):
        raise ReachedModelSelection

    monkeypatch.setattr(server, 'read_slot_models', model_selection)
    with pytest.raises(ReachedModelSelection):
        asyncio.run(hub.dispatch_slot(slot_id, 'task', cwd))
