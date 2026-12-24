"""Exercise the live dispatch boundaries with isolated, deterministic providers."""

import asyncio
import json
import subprocess
import sys
from unittest.mock import AsyncMock

import pytest

import chat_access
import hierarchy_provider as provider
import odyssey_web
import opencode_ops
import server
import swarm_browser as browser
import web_ops


@pytest.mark.parametrize("sid", [1, 2, 3, 4, 5, 7, 8])
def test_context_and_browser_for_each_minion(monkeypatch, sid):
    hub = server.hub
    slot = chat_access.CLAUDE_UNIT if sid == 8 else hub.get_slot_cfg(sid)
    monkeypatch.setattr(hub, "hierarchy_roster", AsyncMock(return_value={sid: "qa"}))
    invoke = AsyncMock(return_value="Listo")
    monkeypatch.setattr(provider, "invoke", invoke)
    monkeypatch.setattr(chat_access, "claude_turn", invoke)
    options = {"model": "test", "effort": "low"} if sid != 8 else None
    result = asyncio.run(
        hub.hierarchy_turn(
            sid,
            system="Reglas",
            payload="{}",
            schema=None,
            cwd="",
            images=[],
            worker=False,
            allow_write=False,
            web_chat=True,
            leader_options=options,
        )
    )
    assert result == "Listo"
    call = invoke.await_args.kwargs
    assert call["web_chat"] and not call["allow_write"] and not call["worker"]
    assert all(
        s in call["system"]
        for s in [
            "Reglas",
            ".eter Swarm",
            ".eter swarn",
            slot["name"],
            slot["role"],
            "solo lectura",
            chat_access._RESPONSIBILITIES[sid],
        ]
    )
    assert "navegador" not in chat_access.swarm_context(slot)


def test_opencode_uses_only_keywords_then_opens_link(monkeypatch):
    url = "https://example.org/"

    def hits(query):
        assert query == "Python asyncio"
        return [{"title": "Docs", "url": url, "snippet": "resultado"}]

    monkeypatch.setattr(odyssey_web, "search", hits)
    monkeypatch.setattr(
        odyssey_web,
        "read_page",
        lambda u: {
            "url": u,
            "title": "Docs",
            "text": "Contenido verificado",
            "html": "never",
            "links": [],
        },
    )
    run = AsyncMock(
        side_effect=[
            '{"eterweb":{"query":"Python asyncio"}}',
            '{"eterweb":{"url":"https://example.org/"}}',
            "Respuesta",
        ]
    )
    result = asyncio.run(browser.opencode_chat(run, system="reglas", payload="PRIVADO"))
    assert result == "Respuesta" and run.await_count == 3
    assert "resultado" in run.await_args_list[1].kwargs["payload"]
    payload = run.await_args.kwargs["payload"]
    assert "Contenido verificado" in payload and "never" not in payload


def test_opencode_browser_error_and_repetition(monkeypatch):
    def fail(url):
        raise OSError("SECRETO")

    monkeypatch.setattr(odyssey_web, "read_page", fail)
    req = '{"eterweb":{"url":"https://example.org"}}'
    run = AsyncMock(side_effect=[req, "No se pudo verificar."])
    answer = asyncio.run(browser.opencode_chat(run, system="", payload="{}"))
    assert answer.startswith("No se pudo verificar.") and "Aviso" in answer
    assert "SECRETO" not in run.await_args.kwargs["payload"]
    run = AsyncMock(return_value=req)
    with pytest.raises(RuntimeError, match="consulta web"):
        asyncio.run(browser.opencode_chat(run, system="", payload="{}"))
    assert run.await_count == 2


def test_browser_stdio_public_only():
    requests = [{"id": 1, "method": "initialize"}, {"id": 2, "method": "tools/list"}]
    for url in (
        "https://127.0.0.1/",
        "https://[::1]/",
        "file:///etc/hosts",
        "https://user:TOKEN_DE_PRUEBA@example.com",
        "http://example.com",
    ):
        requests.append(
            {
                "id": len(requests) + 1,
                "method": "tools/call",
                "params": {"name": "open", "arguments": {"url": url}},
            }
        )
    p = subprocess.run(
        browser.COMMAND,
        input="".join(json.dumps(r) + "\n" for r in requests),
        text=True,
        capture_output=True,
        timeout=8,
        check=True,
    )
    replies = [json.loads(line)["result"] for line in p.stdout.splitlines()]
    assert len(replies) == len(requests)
    assert {r["name"] for r in replies[1]["tools"]} == {"search", "open"}
    assert all(r["isError"] for r in replies[2:]) and "TOKEN_DE_PRUEBA" not in p.stdout


@pytest.mark.parametrize(
    "mode", ["web", "fatal", "other", "early", "stderr", "crash", "noanswer", "worker"]
)
def test_recovery_only_after_web_error(tmp_path, monkeypatch, mode):
    cli = tmp_path / "opencode"
    cli.write_text(
        f"#!{sys.executable}\nmode={mode!r}\n"
        + """
import json, os, sys
sys.stdin.read()
cfg=json.loads(os.environ['OPENCODE_CONFIG_CONTENT'])
if mode!='worker': assert cfg['permission']=={'*':'deny'}
def emit(t,**part):
    print(json.dumps({'type':t,'part':part}))
emit('text',text='PREVIO')
emit('tool_use',tool='shell' if mode=='other' else 'websearch',state={'status':'error','error':'Web search cancelled'})
emit('step_finish',reason='tool-calls')
if mode not in ('early','noanswer'):emit('text',text='Respuesta conservada')
if mode=='fatal':print(json.dumps({'type':'error','message':'usage limit SECRETO'}))
if mode=='stderr':print('SECRETO',file=sys.stderr)
sys.exit(19 if mode=='crash' else 1)
"""
    )
    cli.chmod(0o700)
    monkeypatch.setattr(opencode_ops, "OPENCODE_BIN", str(cli))
    turn = provider.invoke(
        slot={"code": "UNIT-07", "provider": "opencode", "model": "test"},
        system="test",
        payload="{}",
        schema=None,
        cwd=str(tmp_path),
        worker=mode == "worker",
        web_chat=mode != "worker",
        allow_write=False,
        images=[],
    )
    if mode == "web":
        answer = asyncio.run(turn)
        assert (
            "Respuesta conservada" in answer
            and "Aviso" in answer
            and "PREVIO" not in answer
        )
    else:
        with pytest.raises(RuntimeError) as error:
            asyncio.run(turn)
        assert "SECRETO" not in str(error.value)
        if mode == "fatal":
            assert "cuota" in str(error.value)
        if mode == "noanswer":
            assert "búsqueda" in str(error.value)


def test_search_rejects_relative_and_ranks_relevant(monkeypatch):
    class Search:
        def __init__(self, **opts):
            pass

        def text(self, *a, backend, **k):
            return [
                {
                    "title": "Docs",
                    "href": "/bad"
                    if backend == "google"
                    else "https://docs.example/asyncio",
                    "body": "Python asyncio",
                }
            ]

    monkeypatch.setattr(web_ops, "DDGS", Search)
    assert (
        web_ops.search_web("Python asyncio", 1)[0]["url"]
        == "https://docs.example/asyncio"
    )
    from io import BytesIO

    rss = b"<rss><channel><item><title>Python</title><link>https://example.org/</link></item></channel></rss>"
    monkeypatch.setattr(
        odyssey_web.urllib.request, "urlopen", lambda *a, **kw: BytesIO(rss)
    )
    assert (
        odyssey_web.search("Python asyncio")[0]["url"] == "https://docs.example/asyncio"
    )
