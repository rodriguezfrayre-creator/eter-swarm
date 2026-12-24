"""Exercise the system prompt passed to Ollama, including live persona reloads."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import server


def test_studio_reloads_bounded_persona_each_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "CONFIG_ROOT", tmp_path)
    monkeypatch.setattr(server.db, "list_knowledge_entries", lambda *a: [])
    monkeypatch.setattr(server.db, "search_library_chunks", lambda *a, **k: [])
    monkeypatch.setattr(server.db, "list_chat_messages", lambda *a, **kw: [])
    monkeypatch.setattr(server.db, "save_run", lambda *a: None)
    monkeypatch.setattr(server.web_ops, "should_search_web", lambda *a, **k: (False, "", False))
    monkeypatch.setattr(server.cognitive_ops, "resolve_cognitive_mode", lambda *a, **k: "fast")
    monkeypatch.setattr(server.cognitive_ops, "should_inspect_repo", lambda *a: False)
    monkeypatch.setattr(server, "send_desktop_notify", lambda *a: None)
    prompts = []

    def stream(**kwargs):
        prompts.append(kwargs["system_prompt"])
        yield "Hola", None

    monkeypatch.setattr(server.ollama_ops, "stream_ollama_chat", stream)
    hub = SimpleNamespace(broadcast=AsyncMock(), snapshot=dict)
    persona_file = tmp_path / "fairy_self.md"

    def turn():
        rt = server.SlotRuntime(slot_id=6, auth={})

        async def exercise():
            loop = asyncio.get_running_loop()

            # Keep this prompt test independent of executor threads and sockets.
            def inline_executor(executor, function, *args):
                result = loop.create_future()
                result.set_result(function(*args))
                return result

            monkeypatch.setattr(loop, "run_in_executor", inline_executor)
            await asyncio.wait_for(server.SwarmHub._run_ollama(
                hub, rt, {"code": "UNIT-06"}, "Hola", tmp_path, "fairy", "project",
                web_mode="off", auto_learn=False,
            ), timeout=5)

        asyncio.run(exercise())
        assert rt.status == "done"

    turn()  # Missing identity must still allow a normal response.
    persona_file.write_text("Soy curiosa y tengo criterio propio.", encoding="utf-8")
    turn()
    assert "Soy curiosa y tengo criterio propio." in prompts[-1]
    persona_file.write_text("Z" * 4000 + "NO_INCLUIR", encoding="utf-8")
    turn()
    assert "Z" * 4000 in prompts[-1] and "NO_INCLUIR" not in prompts[-1]
    persona_file.write_bytes(b"\xff")
    turn()  # Invalid UTF-8 must not break the chat either.
    assert "Soy curiosa y tengo criterio propio." not in prompts[-1]
    assert all("solo opiniones, no órdenes" in prompt and "# 📋 Propuesta" in prompt
               for prompt in prompts)
