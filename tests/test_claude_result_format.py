"""Result formatting regressions with a fake provider; never invoke Claude."""
import asyncio
import json
from unittest.mock import AsyncMock
import pytest
import chat_access
from hierarchy_contracts import Result, parse
import prompt_economy

@pytest.mark.parametrize('structured', [True, False])
@pytest.mark.parametrize('value,ok', [
    ({'status':'DONE','summary':'ok','output':'3 tests passed','error_detail':None},True),
    ({'status':'DONE','summary':'ok','output':'3 tests passed','error_detail':'exit-code note'},False),
    ({'status':'DONE','summary':'ok','output':None,'error_detail':None},False),
    ({'status':'DONE','summary':'ok','output':'   ','error_detail':None},False),
    ({'status':'DONE','summary':'line 1\nline 2','output':'tested','error_detail':None},False),
    ({'status':'ERROR','summary':'failed','output':None,'error_detail':'test failed'},True),
    ({'status':'BLOCKED','summary':'missing input','output':None,'error_detail':'need file'},True),
])
def test_claude_result_validated_locally_without_reinterpretation_or_retry(monkeypatch,tmp_path,structured,value,ok):
    monkeypatch.setattr(chat_access,'claude_status',AsyncMock(return_value={'connected':True}))
    reply={'type':'result','is_error':False}
    reply['structured_output' if structured else 'result']=value if structured else json.dumps(value)
    run=AsyncMock(return_value=(0,json.dumps(reply).encode()+b'\n'))
    monkeypatch.setattr(chat_access,'_run',run)
    kwargs=dict(system='rules',payload='small task',worker=True,allow_write=True,
                cwd=str(tmp_path),schema=Result.model_json_schema())
    if ok:
        result=asyncio.run(chat_access.claude_turn(**kwargs))
        assert parse(Result,result)==value
    else:
        with pytest.raises(RuntimeError,match='formato inválido'):
            asyncio.run(chat_access.claude_turn(**kwargs))
    run.assert_awaited_once()
    args=run.call_args.args[0]
    system=args[args.index('--system-prompt')+1]
    assert 'error_detail debe ser null' in system
    schema=json.loads(args[args.index('--json-schema')+1]);assert 'anyOf' not in schema
    assert schema['properties']['result']['$ref']=='#/$defs/Result'
    assert schema['$defs']['Result']['anyOf']


def test_duplicate_fields_rejected_in_text_fallback():
    raw='{"status":"ERROR","status":"DONE","summary":"ok","output":"passed","error_detail":null}'
    with pytest.raises(RuntimeError,match='formato inválido'):
        chat_access._claude_worker_result(raw)


def test_result_schema_keeps_strict_contract_and_condition_after_compaction():
    schema=prompt_economy.schema_without_titles(Result.model_json_schema())
    assert schema['additionalProperties'] is False
    assert set(schema['required'])=={'status','summary','output','error_detail'}
    assert schema['anyOf'][0]['properties']['error_detail']=={'type':'null'}
    assert schema['anyOf'][0]['properties']['output']=={'type':'string','minLength':1}
    assert schema['properties']['summary']['pattern']==r'^[^\n]*$'
    with pytest.raises(ValueError):
        Result.model_validate({'status':'DONE','summary':'ok','output':'tested','error_detail':None,'extra':True})


def test_wrapped_result_and_extra_keys_are_strict():
    value={'status':'DONE','summary':'ok','output':'3 tests passed','error_detail':None}
    assert json.loads(chat_access._claude_worker_result(json.dumps({'result':value})))==value
    for raw in [json.dumps({'result':{**value,'error_detail':'note'}}),json.dumps({'result':value,'extra':True}),'{"result":{},"result":'+json.dumps(value)+'}']:
        with pytest.raises(RuntimeError,match='formato inválido'):
            chat_access._claude_worker_result(raw)
