import asyncio
import io
import json
from unittest.mock import AsyncMock
import pytest
import db
import usage_meter as meter
import prompt_economy


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'usage.db')
    db.init_db()
    return {'mission_id': 'mission-test', 'project_id': 'project', 'revision': 1}


def test_compaction_preserves_every_string_and_value():
    value = {'instruction': '  dos espacios\n línea `literal` 😳', 'dependencies':
             {'a': '  salida íntegra\n\n', 'b': {'nested': [1, None, True]}}}
    packed = prompt_economy.compact(value)
    assert json.loads(packed) == value
    assert len(packed.encode()) < len(json.dumps(value, ensure_ascii=False).encode())


def test_cumulative_codex_cache_and_reasoning_are_not_double_counted():
    event = lambda **usage: json.dumps({'type': 'turn.completed', 'usage': usage}).encode()+b'\n'
    stream = io.BytesIO(event(input_tokens=100, cached_input_tokens=80, output_tokens=10,
                             reasoning_output_tokens=4)+event(input_tokens=120, output_tokens=12))
    result = meter.read_events(stream, 'codex')
    assert result == dict(input_tokens=120, cached_input_tokens=80, cache_write_input_tokens=None,
                          output_tokens=12, reasoning_output_tokens=4)


def test_opencode_steps_are_added_but_duplicate_ids_are_not():
    def event(i, n):
        return json.dumps({'type': 'step_finish', 'sessionID': 's', 'part': {'id': i,
            'tokens': {'input': n, 'output': 5, 'reasoning': 2, 'cache': {'read': 8}}}}).encode()+b'\n'
    result = meter.read_events(io.BytesIO(event('a', 10)+event('a', 10)+event('b', 20)), 'opencode')
    assert result['input_tokens'] == 30 and result['output_tokens'] == 10
    assert result['cached_input_tokens'] == 16 and result['reasoning_output_tokens'] == 4
    assert result['cache_write_input_tokens'] is None


def test_failed_attempt_and_unknown_usage_remain_visible_without_content(store):
    secret = 'private prompt and output must never be logged'
    with meter.scope(store, 5, 'planning', 12):
        with pytest.raises(RuntimeError):
            with meter.attempt('codex', 'model', 'medium', secret, secret):
                raise RuntimeError(secret)
        with meter.attempt('codex', 'fallback', 'low', secret, secret) as m:
            m.report({'input_tokens': 8, 'output_tokens': 0})
    rows = db.list_mission_events('mission-test', include_usage=True)
    assert secret not in json.dumps(rows)
    details = [r['details'] if 'details' in r else json.loads(r['details_json']) for r in rows]
    assert [d['attempt'] for d in details] == [1, 2]
    assert details[0]['input_tokens'] is None
    g = meter.summary('project')['groups'][0]
    assert (g['attempts'], g['failed_attempts'], g['measured_attempts']) == (2, 1, 1)
    assert g['input_tokens'] == 8 and g['cached_input_tokens'] is None
    assert meter.summary('other')['groups'] == []


def test_cancellation_is_recorded(store):
    with meter.scope(store, 4, 'execution'):
        with pytest.raises(asyncio.CancelledError):
            with meter.attempt('codex', 'model', 'medium', '', ''):
                raise asyncio.CancelledError()
    assert meter.summary()['groups'][0]['failed_attempts'] == 1


def test_concurrent_calls_keep_project_phase_and_agent_separate(store):
    async def run(sid, project, stage):
        with meter.scope(dict(store, project_id=project), sid, stage):
            await asyncio.sleep(0)
            with meter.attempt('codex', 'm', 'medium', '', '') as m:
                m.report({'input_tokens': sid})
    async def all_calls():
        await asyncio.gather(run(4, 'a', 'review'), run(5, 'b', 'execution'))
    asyncio.run(all_calls())
    assert meter.summary('a')['groups'][0]['input_tokens'] == 4
    assert meter.summary('b')['groups'][0]['phase'] == 'execution'


def test_provider_stream_is_measured_before_temporary_log_is_deleted(store):
    raw = b'{"type":"turn.completed","usage":{"input_tokens":99,"output_tokens":7}}\n'
    stream = io.BytesIO(raw)
    with meter.scope(store, 5, 'synthesis'):
        with meter.capture(stream, 'codex', 'm', 'medium', 'system', 'payload'):
            pass
    assert meter.summary()['groups'][0]['input_tokens'] == 99


def test_claude_records_native_usage_without_summing_cache_twice(store, monkeypatch):
    import chat_access
    monkeypatch.setattr(chat_access, 'claude_status', AsyncMock(return_value={'connected': True}))
    reply = {'result': 'ok', 'usage': {'input_tokens': 10, 'output_tokens': 5,
              'cache_read_input_tokens': 80, 'cache_creation_input_tokens': 20}}
    monkeypatch.setattr(chat_access, '_run', AsyncMock(return_value=(0, json.dumps(reply).encode())))
    with meter.scope(store, 8, 'planning'):
        assert asyncio.run(chat_access.claude_turn(system='private', payload='private', worker=False,
                                                  allow_write=False)) == 'ok'
    g = meter.summary()['groups'][0]
    assert (g['input_tokens'], g['cached_input_tokens'], g['cache_write_input_tokens']) == (10, 80, 20)
    assert g['reasoning_output_tokens'] is None



def test_phase_endpoint_only_returns_counters(store, monkeypatch):
    from fastapi.testclient import TestClient
    import server
    monkeypatch.setattr(server, 'hub', server.hub)
    with meter.scope(store, 5, 'planning'):
        with meter.attempt('codex', 'demo', 'medium', 'private instructions', 'private output') as m:
            m.report({'input_tokens': 10, 'cached_input_tokens': 4, 'output_tokens': 2})
    response = TestClient(server.app).get('/api/usage/phases', params={'project_id': 'project'})
    assert response.status_code == 200
    assert response.json()['groups'][0]['input_tokens'] == 10
    assert 'private' not in response.text
    assert TestClient(server.app).get('/api/usage/phases?project_id=other').json()['groups'] == []


@pytest.mark.parametrize('fail', [False, True])
def test_actual_codex_adapter_records_usage_from_cli_stub(store, tmp_path, fail):
    import sys
    import hierarchy_provider as provider
    script = tmp_path / 'cli'
    script.write_text('#!'+sys.executable+'\n'+'''import sys,json,pathlib
args=sys.argv
pathlib.Path(args[args.index('-o')+1]).write_text('answer')
print(json.dumps({'type':'turn.completed','usage':{'input_tokens':101,'cached_input_tokens':80,'output_tokens':9}}))
sys.exit(1 if sys.stdin.read()=='fail' else 0)
''')
    script.chmod(0o700)
    options = dict(slot={'_bin': str(script), '_profile': str(tmp_path), 'model': 'demo'},
                   system='instructions', payload='fail' if fail else 'work',
                   schema=None, cwd=str(tmp_path), worker=False, allow_write=False, images=[])
    with meter.scope(store, 4, 'review'):
        if fail:
            with pytest.raises(RuntimeError):
                asyncio.run(provider.invoke(**options))
        else:
            assert asyncio.run(provider.invoke(**options)) == 'answer'
    g = meter.summary('project')['groups'][0]
    assert g['input_tokens'] == 101 and g['cached_input_tokens'] == 80
    assert g['failed_attempts'] == int(fail)


def test_schema_annotations_are_reduced_without_touching_constraints_or_values():
    original = {'title': 'Model', 'type': 'object', 'required': ['title'],
        'properties': {'title': {'title': 'Title', 'type': 'string', 'minLength': 3},
                       'data': {'const': {'title': 'must remain exact'}, 'description': 'Keep this'}},
        'additionalProperties': False}
    optimized = prompt_economy.schema_without_titles(original)
    assert optimized['properties']['title'] == {'type': 'string', 'minLength': 3}
    assert optimized['properties']['data'] == original['properties']['data']
    assert optimized['additionalProperties'] is False and optimized['required'] == ['title']
    assert original['title'] == 'Model'  # caller schema is never mutated


def test_opencode_missing_step_field_marks_subtotal_incomplete(store):
    rows = [ {'type': 'step_finish', 'part': {'id': 'a', 'tokens': {'input': 10, 'output': 4, 'cache': {'read': 0}}}},
             {'type': 'step_finish', 'part': {'id': 'b', 'tokens': {'input': 20, 'output': 6}}} ]
    stream = io.BytesIO(b''.join(json.dumps(r).encode()+b'\n' for r in rows))
    with meter.scope(store, 7, 'execution'):
        with meter.capture(stream, 'opencode', 'model', '', '', ''):
            pass
    g = meter.summary()['groups'][0]
    assert g['input_tokens'] == 30 and g['cached_input_tokens'] == 0
    assert g['metric_coverage']['input_tokens'] == 1
    assert g['metric_coverage']['cached_input_tokens'] == 0


def test_claude_streaming_usage_survives_cancellation_as_partial(store, monkeypatch):
    import chat_access
    monkeypatch.setattr(chat_access, 'claude_status', AsyncMock(return_value={'connected': True}))
    async def interrupted(*args, on_stdout=None, **kwargs):
        event = {'type': 'assistant', 'message': {'id': 'message-1',
                  'usage': {'input_tokens': 15, 'output_tokens': 3}}}
        on_stdout(json.dumps(event).encode()+b'\n')
        raise asyncio.CancelledError()
    monkeypatch.setattr(chat_access, '_run', interrupted)
    with meter.scope(store, 8, 'planning'):
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(chat_access.claude_turn(system='private', payload='private', worker=False,
                                                allow_write=False))
    g = meter.summary()['groups'][0]
    assert g['input_tokens'] == 15 and g['failed_attempts'] == 1
    assert g['metric_coverage']['input_tokens'] == 0  # captured subtotal, not full call


def test_claude_real_stream_reader_keeps_received_usage_on_timeout(store, tmp_path, monkeypatch):
    import sys
    import chat_access
    script = tmp_path / 'claude-stub'
    script.write_text('#!'+sys.executable+'\n'+'''import json,time
print(json.dumps({'type':'assistant','message':{'id':'m','usage':{'input_tokens':42,'output_tokens':2}}}), flush=True)
time.sleep(30)
''')
    script.chmod(0o700)
    monkeypatch.setattr(chat_access, 'CLAUDE_BIN', str(script))
    with meter.scope(store, 8, 'review'):
        with pytest.raises(TimeoutError):
            with meter.attempt('claude', 'demo', '', '', '') as m:
                asyncio.run(chat_access._run([], timeout=0.2, on_stdout=m.claude_chunk))
    g = meter.summary()['groups'][0]
    assert g['input_tokens'] == 42 and g['failed_attempts'] == 1
    assert g['metric_coverage']['input_tokens'] == 0


@pytest.mark.parametrize('flow,system,data,worker,expected', [
    ({}, '', {'phase':'PLANNING'}, False, 'planning'),
    ({}, 'Eres el IA Crítico.', {}, False, 'review'),
    ({}, '', {'phase':'DEBATING'}, False, 'consolidation'),
    ({}, '', {'phase':'WAITING_APPROVAL'}, False, 'revision'),
    ({}, '', {}, True, 'execution'),
    ({}, '', {'phase':'COMPLETED'}, False, 'synthesis'),
    ({'chatting':True}, '', {}, False, 'chat'),
    ({'_usage_phase':'research'}, '', {}, False, 'research'),
])
def test_phase_attribution(flow, system, data, worker, expected):
    assert meter.phase(flow, system, data, worker) == expected


def test_telemetry_storage_failure_does_not_fail_a_model_call(store, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError('database unavailable')
    monkeypatch.setattr(db, 'append_mission_event', broken)
    with meter.scope(store, 5, 'planning'):
        with meter.attempt('codex', 'demo', '', '', '') as m:
            m.report({'input_tokens': 5})
