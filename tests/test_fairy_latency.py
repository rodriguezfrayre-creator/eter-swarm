"""Check routing budgets and the actual Ollama request path without a live model."""
import io
import json

import pytest

import ollama_ops


@pytest.fixture
def schemas():
    names = dict.fromkeys(name for _, group in ollama_ops._TOOL_ROUTES for name in group)
    return [{"type": "function", "function": {"name": name}} for name in names]


@pytest.mark.parametrize("prompt,allowed,required", [
    ("Hola Fairy, ¿cómo estás?", set(), set()),
    ("Me gusta este programa digital", set(), set()),
    ("Lee el manual.pdf", {"read_pdf", "read_document", "inspect_pdf_page", "search_library", "analyze_csv"}, {"read_pdf"}),
    ("Busca en internet noticias", {"web_search", "fetch_webpage", "search_youtube", "analyze_youtube_video"}, {"web_search", "search_youtube", "analyze_youtube_video"}),
    ("Abre esta página web https://example.com", {"web_search", "fetch_webpage"}, {"fetch_webpage"}),
    ("Pregunta a Astra", {"consult_specialist"}, {"consult_specialist"}),
    ("¿Qué sabes de mí?", {"remember_fact", "recall_facts", "forget_fact"}, {"recall_facts"}),
    ("Cuánto es 20 * 3", {"system_health", "calc_eval"}, {"calc_eval"}),
])
def test_select_tools_for_prompt(schemas, prompt, allowed, required):
    selected = ollama_ops.select_tools_for_prompt(prompt, schemas)
    names = {tool["function"]["name"] for tool in selected}
    assert required <= names <= allowed
    assert len(selected) <= 5
    assert len(schemas) == 23


@pytest.mark.parametrize("prompt,required", [
    *[(prompt, {"read_my_persona", "update_my_persona"}) for prompt in (
        "Tu personalidad", "Tu identidad", "Tu carácter", "¿Quién quieres ser?",
        "Tus gustos", "Actualiza tu personalidad", "Decides tú",
    )],
    *[(prompt, {"search_youtube", "analyze_youtube_video"}) for prompt in (
        "YouTube", "un vídeo", "un tutorial", "este canal", "investiga", "busca",
    )],
])
def test_persona_and_youtube_routes(schemas, prompt, required):
    assert {tool["function"]["name"] for tool in
            ollama_ops.select_tools_for_prompt(prompt, schemas)} == required


@pytest.mark.parametrize("prompt,required", [
    ("Revisa el archivo, ejecuta pytest y muestra git diff", {"run_tests", "git_status_diff"}),
    ("Consulta a Silver y busca en internet el manual.pdf", {"consult_specialist", "web_search", "read_pdf"}),
])
def test_mixed_routing_keeps_explicit_actions_under_budget(schemas, prompt, required):
    selected = ollama_ops.select_tools_for_prompt(prompt, schemas)
    assert required <= {tool["function"]["name"] for tool in selected}
    assert len(selected) <= 5


def test_selection_only_returns_available_schemas(schemas):
    available = [tool for tool in schemas if tool["function"]["name"] == "read_pdf"]
    assert ollama_ops.select_tools_for_prompt("Lee el PDF", available) == available
    assert ollama_ops.select_tools_for_prompt("Consulta a Astra", available) == []


@pytest.mark.parametrize("effort,mode,prompt,expected", [
    ("low", "auto", "Hola", False),
    ("medium", "auto", "Hola", False),
    ("medium", "auto", "Explica qué es Python", False),
    ("high", "auto", "Hola", True),
    ("medium", "reflect", "Hola", True),
    ("low", "deep", "Hola", True),
    ("low", "auto", "Piensa a fondo sobre esto", True),
])
def test_chat_goes_directly_to_streaming(monkeypatch, effort, mode, prompt, expected):
    requests = []
    monkeypatch.setattr(ollama_ops.fairy_memory, "recall_facts", lambda *args, **kw: [])
    monkeypatch.setattr(ollama_ops, "fairy_tool_schemas", lambda: ollama_ops.LOCAL_TOOLS)

    def urlopen(req, **kwargs):
        requests.append(json.loads(req.data))
        return io.BytesIO(b'{"message":{"content":"Hola"}}\n{"done":true}\n')

    monkeypatch.setattr(ollama_ops.urllib.request, "urlopen", urlopen)
    output = list(ollama_ops.stream_ollama_chat(
        "fairy", prompt, effort=effort, cognitive_mode=mode, enable_tools=True,
    ))
    assert len(requests) == 1
    assert requests[0]["stream"] is True
    assert requests[0]["think"] is expected
    assert requests[0]["tools"] == []
    assert output[0] == ("Hola", None)


def test_tool_phase_sends_only_selected_schemas(monkeypatch, schemas):
    requests = []
    monkeypatch.setattr(ollama_ops.fairy_memory, "recall_facts", lambda *args, **kw: [])
    monkeypatch.setattr(ollama_ops, "fairy_tool_schemas", lambda: schemas)

    def urlopen(req, **kwargs):
        payload = json.loads(req.data)
        requests.append(payload)
        return io.BytesIO(b'{"message":{"content":"Resumen verificado"}}')

    monkeypatch.setattr(ollama_ops.urllib.request, "urlopen", urlopen)
    list(ollama_ops.stream_ollama_chat("fairy", "Lee manual.pdf", enable_tools=True))
    assert len(requests) == 1
    assert requests[0]["tools"] == ollama_ops.select_tools_for_prompt("Lee manual.pdf", schemas)
    assert len(requests[0]["tools"]) <= 5
    assert requests[0]["think"] is False
