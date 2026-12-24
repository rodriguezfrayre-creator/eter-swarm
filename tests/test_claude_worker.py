"""Claude Worker contracts; deterministic fakes, no model/API calls."""
import asyncio
import importlib.util
import json
from pathlib import Path
from unittest.mock import AsyncMock
import pytest
import chat_access
import hierarchy
import worker_tools
from test_hierarchy import env, submit, version, task

@pytest.mark.parametrize('write,network', [(True,False),(True,True),(False,False)])
def test_claude_worker_only_gets_project_mcp(monkeypatch,tmp_path,write,network):
    monkeypatch.setattr(chat_access,'claude_status',AsyncMock(return_value={'connected':True}))
    run=AsyncMock(return_value=(0,b'{"type":"result","structured_output":{"status":"DONE","summary":"ok","output":"checked","error_detail":null}}\n'))
    monkeypatch.setattr(chat_access,'_run',run)
    result=asyncio.run(chat_access.claude_turn(system='rules',payload='task',worker=True,allow_write=write,
        allow_network=network,cwd=str(tmp_path),schema={'type':'object'},leader_options={'model':'sonnet','effort':'medium'}))
    assert json.loads(result)['status']=='DONE'
    args=run.call_args.args[0];assert args[args.index('--tools')+1]==''
    assert args[args.index('--allowedTools')+1]=='mcp__swarm_project__exec'
    conf=json.loads(args[args.index('--mcp-config')+1]);tool=conf['mcpServers']['swarm_project']
    assert str(tmp_path) in args[args.index('--system-prompt')+1]
    assert 'Usa rutas relativas' in args[args.index('--system-prompt')+1]
    assert tool['alwaysLoad'] is True
    assert 'workspace' not in conf['mcpServers']
    assert tool['args'][-3:]==[str(tmp_path),'network' if network else 'none','write' if write else 'read-only']
    assert '--dangerously-skip-permissions' not in args and run.call_args.kwargs['timeout']==1800
    assert args[args.index('--model')+1]=='sonnet'


def test_missing_terminal_blocks_before_inference(monkeypatch,tmp_path):
    import hierarchy_provider
    monkeypatch.setattr(hierarchy_provider,'oc_terminal_available',lambda:False)
    run=AsyncMock();monkeypatch.setattr(chat_access,'_run',run)
    with pytest.raises(RuntimeError,match='terminal aislado'):
        asyncio.run(chat_access.claude_turn(system='',payload='',worker=True,allow_write=True,cwd=str(tmp_path)))
    run.assert_not_called()


def test_selected_claude_can_implement_its_reviewed_plan(env,monkeypatch):
    async def run():
        monkeypatch.setattr(chat_access,'claude_status',AsyncMock(return_value={'connected':True}))
        monkeypatch.setattr(hierarchy.odyssey_store,'active',lambda _:'main')
        env.roster.side_effect=lambda:{5:'QA'}
        env.tasks=[task('a','UNIT-08 · Claude Code · Código, archivos y pruebas con terminal')]
        state=await submit(env,agent_id=8)
        assert state['state']=='WAITING_APPROVAL' and state['critic_id']==5
        assert not any(x['worker'] for x in env.calls)
        await submit(env,'Apruebo',action='approve',**version(state))
        assert env.engine.view('test')['state']=='COMPLETED'
        assert [x['sid'] for x in env.calls if x['worker']]==[8]
    asyncio.run(run())


def test_real_project_terminal_preserves_readonly_and_network(tmp_path):
    spec=importlib.util.spec_from_file_location('workspace_cli',worker_tools.STUDIO/'tools/workspace_exec.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    (tmp_path/'existing.txt').write_text('original')
    args=module.command(tmp_path,False,'true',readonly=True)
    assert '--unshare-net' in args
    pos=args.index(str(tmp_path));assert args[pos-1]=='--ro-bind'
    code,_=module.run(tmp_path,False,'printf changed > existing.txt',readonly=True)
    assert code!=0 and (tmp_path/'existing.txt').read_text()=='original'
    code,_=module.run(tmp_path,False,'printf changed > existing.txt')
    assert code==0 and (tmp_path/'existing.txt').read_text()=='changed'
