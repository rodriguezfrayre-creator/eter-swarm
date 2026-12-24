import json
from unittest.mock import Mock

import ollama_ops as oo


def test_local_memory_closed_to_tools(monkeypatch):
    sent = []
    monkeypatch.setattr(oo, 'extended_fairy_context', lambda q,p: 'private-marker')
    monkeypatch.setattr(oo, 'fairy_tool_schemas', list)
    monkeypatch.setattr(oo, 'select_tools_for_prompt', lambda *a: [{'type':'function','function':{'name':'test'}}])
    monkeypatch.setattr(oo.fairy_memory, 'recall_facts', lambda *a,**k: [])
    class Stream:
        def __enter__(self): return self
        def __exit__(self,*a): pass
        def read(self): return b'{"message":{"content":"draft"}}'
        def __iter__(self): return iter([b'{"done":true,"message":{"content":"OK"}}'])
    def fake(req, **kwargs):
        sent.append(json.loads(req.data))
        return Stream()
    monkeypatch.setattr(oo.urllib.request,'urlopen',fake)
    list(oo.stream_ollama_chat('fairy-eter:latest','prompt',memory_query='request',
                               memory_project='test',enable_tools=True))
    assert len(sent) == 2 and 'private-marker' not in str(sent[0])
    assert not sent[1]['tools'] and 'private-marker' in str(sent[1]['messages'][0])
    sent.clear()
    for model, query in [('other','request'),('fairy-eter:latest','')]:
        list(oo.stream_ollama_chat(model,'prompt',memory_query=query))
    monkeypatch.setattr(oo,'OLLAMA_URL','https://example.invalid')
    list(oo.stream_ollama_chat('fairy-eter:latest','prompt',memory_query='request'))
    assert 'private-marker' not in str(sent)


def test_memory_process_failure_is_optional(tmp_path,monkeypatch):
    monkeypatch.setenv('HOME',str(tmp_path))
    for filename in ('.venv/bin/python','agent/swarm_memory.py'):
        f=tmp_path/'proyectos/whatsapp-fairy'/filename
        f.parent.mkdir(parents=True,exist_ok=True)
        f.touch()
    monkeypatch.setattr(oo.subprocess,'run',Mock(side_effect=OSError('unavailable')))
    assert oo.extended_fairy_context('hello','demo') == ''
