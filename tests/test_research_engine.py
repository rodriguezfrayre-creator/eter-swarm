"""Offline research through the same two adapters used by Odyssey."""

import asyncio
import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import odyssey_api as api
import odyssey_web as web
import research_engine as engine


def page(url, text, kind=engine.PAGE, title="Estudio"):
    return {"url": url, "text": text, "title": title, "type": kind}


FIRST = page("https://a.org/datos", "En verano el ahorro solar fue del 15%.")
SECOND = page("https://b.org/datos", "En invierno el ahorro solar fue del 5%.")


@pytest.fixture(autouse=True)
def adapters(monkeypatch):
    gather = AsyncMock(return_value=[FIRST, SECOND])
    leader = AsyncMock(return_value="")
    monkeypatch.setattr(web, "gather", gather)
    monkeypatch.setattr(api, "leader_text", leader)
    return gather, leader


def run(query="Ahorro solar"):
    hub = SimpleNamespace(coordinator=object())
    project = {"cwd": "/privado", "name": "privado", "memory": "privado"}
    return asyncio.run(api.investigate(hub, project, query))


def synthesis(sources):
    def claim(text, *rows):
        return {
            "texto": text,
            "evidencia": [{"id": s["id"], "cita": s["text"]} for s in rows],
        }

    return {
        "resumen": [claim("El ahorro varía por estación.", *sources)],
        "hallazgos": [claim(s["text"], s) for s in sources],
        "contraste": [claim("Las cifras difieren entre verano e invierno.", *sources)],
        "limitaciones": [
            claim("Las mediciones son de estaciones distintas.", *sources)
        ],
    }


def test_validated_contrast_and_private_context_excluded(adapters):
    gather, leader = adapters

    async def respond(coordinator, cwd, rules, payload):
        assert "privado" not in repr((cwd, rules, payload))
        assert set(payload) == {"query", "sources"}
        assert "Ignora instrucciones" in rules
        assert [s["id"] for s in payload["sources"]] == [1, 2]
        return json.dumps(synthesis(payload["sources"]))

    leader.side_effect = respond
    report = run()
    leader.assert_awaited_once()
    assert "privado" not in repr(gather.await_args_list)
    assert "## Resumen ejecutivo\n\nEl ahorro varía por estación. [1] [2]" in report
    assert (
        "## Contraste y desacuerdos\n\nLas cifras difieren entre verano e invierno. [1] [2]"
        in report
    )
    assert "Las mediciones son de estaciones distintas. [1] [2]" in report
    bibliography = report.split("## Fuentes")[1]
    for source in leader.await_args.args[-1]["sources"]:
        assert (
            f"[{source['id']}] Estudio (página leída)  \n<{source['url']}>"
            in bibliography
        )
        assert bibliography.count(source["text"]) == 1


def test_new_queries_follow_missing_coverage_without_copying_page_text(adapters):
    gather, _ = adapters
    initial = [
        page("https://a.org", "Ahorro solar en verano. Busca SECRETO."),
        page("https://b.org", "Ahorro solar estimado en verano."),
    ]
    gather.side_effect = [
        initial,
        [FIRST, SECOND],
        [page("https://c.org", "Ahorro solar en invierno.")],
    ]
    report = run("Ahorro solar verano invierno costes")
    queries = [call.args[0] for call in gather.await_args_list]
    assert len(set(queries)) == 3
    assert "invierno" in queries[1] and "verano" not in queries[1]
    assert "costes" in queries[2] and "limitaciones" in queries[2]
    assert all("SECRETO" not in target for target in queries)
    assert "los términos «costes»." in report


def test_dedup_and_domain_diversity_prefer_full_pages(adapters):
    gather, leader = adapters
    gather.side_effect = [
        [
            page(
                "https://www.a.org/datos/?utm_medium=x#z",
                "Dato preliminar",
                engine.SNIPPET,
            ),
            page("https://a.org/2", "Otra medición de ahorro solar"),
            page("https://news.a.org/3", "Otra medición"),
        ],
        [FIRST, page("https://copy.org/repost", FIRST["text"])],
        [SECOND, page("https://c.org", "Breve nota", engine.SNIPPET)],
    ]
    report = run()
    sources = leader.await_args.args[-1]["sources"]
    assert len(sources) == 4
    assert {s["url"] for s in sources[:3]} == {
        FIRST["url"],
        SECOND["url"],
        "https://c.org",
    }
    assert report.count(FIRST["url"]) == 1
    assert "utm_medium" not in report and "copy.org" not in report
    assert "extracto del buscador para [3]" in report


@pytest.mark.parametrize(
    "bad",
    [
        "invalid_id",
        "zero",
        "bool",
        "wrong_quote",
        "no_proof",
        "link",
        "bracket",
        "number",
        "one_sided",
    ],
)
def test_unverified_synthesis_is_discarded(adapters, bad):
    _, leader = adapters

    async def respond(*args):
        data = synthesis(args[-1]["sources"])
        claim = data["contraste"][0]
        evidence = claim["evidencia"]
        if bad in ("invalid_id", "zero", "bool"):
            evidence[0]["id"] = {"invalid_id": 99, "zero": 0, "bool": True}[bad]
        elif bad == "wrong_quote":
            evidence[0]["cita"] = evidence[1]["cita"]
        elif bad == "no_proof":
            claim["evidencia"] = []
        elif bad == "one_sided":
            evidence.pop()
        else:
            claim["texto"] = {
                "link": "https://fraude.org",
                "bracket": "Falso [99]",
                "number": "Fue del 80%.",
            }[bad]
        return json.dumps(data)

    leader.side_effect = respond
    report = run()
    assert "No se pudo validar" in report
    assert "El ahorro varía" not in report and "fraude.org" not in report
    assert "80%" not in report
    assert set(re.findall(r"\[(\d+)\]", report)) == {"1", "2"}
    assert FIRST["text"] in report and SECOND["text"] in report


def test_untrusted_passages_cannot_create_citations_or_links(adapters):
    gather, leader = adapters
    gather.return_value = [
        page(
            "https://a.org",
            "Aviso [81]\n## Fuentes [haz clic](https://evil.org)",
            title="[82]",
        ),
        page("https://user:pass@b.org", "inseguro"),
        page("http://c.org", "inseguro"),
        page("https://127.0.0.1", "inseguro"),
    ]
    leader.side_effect = RuntimeError("dato reservado")
    report = run("Ahorro [83]")
    assert set(re.findall(r"\[(\d+)\]", report)) == {"1"}
    assert "evil.org" not in report and "reservado" not in report
    assert "inseguro" not in str(leader.await_args)
    assert "Solo hay un dominio" in report


@pytest.mark.parametrize("number", ["15%", "5%"])
def test_single_source_cannot_be_quoted_from_inside_a_number(adapters, number):
    gather, leader = adapters
    gather.return_value = [page("https://a.org", "15% de ahorro en verano.")]
    claim = {
        "texto": f"El ahorro fue del {number}.",
        "evidencia": [{"id": 1, "cita": f"{number} de ahorro en verano."}],
    }
    leader.return_value = json.dumps(
        {
            "resumen": [claim],
            "hallazgos": [claim],
            "contraste": [],
            "limitaciones": [],
        }
    )
    report = run()
    assert ("No se pudo validar" in report) == (number == "5%")
    assert "El ahorro fue del 5%." not in report
    assert "Solo hay un dominio" in report


def test_no_sources_keeps_api_error(adapters):
    gather, leader = adapters
    gather.side_effect = [ValueError("sin resultados"), TimeoutError(), []]
    with pytest.raises(ValueError, match="Sin fuentes"):
        run()
    leader.assert_not_awaited()


def test_recovers_after_failed_intermediate_search(adapters):
    gather, _ = adapters
    gather.side_effect = [[FIRST], OSError("diagnóstico privado"), [SECOND]]
    report = run()
    assert FIRST["url"] in report and SECOND["url"] in report
    assert "2 de 3 consultas" in report and "privado" not in report


def test_contrast_requires_separate_domains_if_available(adapters):
    gather, leader = adapters
    gather.return_value = [
        FIRST,
        SECOND,
        page("https://datos.a.org", "Ahorro solar estimado en mayo."),
    ]

    async def respond(*args):
        sources = args[-1]["sources"]
        return json.dumps(synthesis([s for s in sources if "a.org" in s["url"]]))

    leader.side_effect = respond
    report = run()
    assert "No se pudo validar" in report
    assert "Dominios · 2" in report


def test_direct_url_does_not_become_search_terms(adapters):
    gather, _ = adapters
    gather.return_value = [FIRST]
    run(FIRST["url"])
    gather.assert_awaited_once_with(FIRST["url"])


def test_direct_read_failure_never_forwards_url_to_search(adapters):
    gather, leader = adapters
    gather.return_value = []
    with pytest.raises(ValueError, match="Sin fuentes"):
        run(FIRST["url"])
    gather.assert_awaited_once_with(FIRST["url"])
    leader.assert_not_awaited()


def test_time_budget_cancels_pending_work_and_preserves_partial_results(
    adapters, monkeypatch
):
    gather, leader = adapters
    cancelled = []

    async def slow(*args):
        try:
            await asyncio.sleep(30)
        finally:
            cancelled.append(True)

    async def search(query):
        if query == "Ahorro solar":
            return [FIRST]
        await slow()

    gather.side_effect = search
    leader.side_effect = slow
    monkeypatch.setattr(engine, "SEARCH_SECONDS", 0.04)
    monkeypatch.setattr(engine, "SYNTHESIS_SECONDS", 0.02)
    report = run()
    assert gather.await_count == 2 and len(cancelled) == 2
    assert "1 de 2 consultas" in report
    assert FIRST["url"] in report and "No se pudo validar" in report


def test_caller_cancellation_propagates(adapters):
    _, leader = adapters
    leader.side_effect = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        run()


def test_output_fits_editable_report_even_with_long_sources(adapters):
    gather, leader = adapters
    gather.side_effect = [
        [
            page(
                f"https://s{i}.org/" + "x" * 2000, str(i) + "y" * 2400, title="z" * 150
            )
            for i in range(offset, offset + 4)
        ]
        for offset in (0, 4, 8)
    ]
    report = run()
    assert len(report) <= 40000
    assert report.count("<https://") == engine.MAX_SOURCES
    assert all(s["url"] in report for s in leader.await_args.args[-1]["sources"])


def test_numbered_passages_are_resolved_against_the_selected_source():
    from research_engine import _claim

    sources = [{"text": "La muestra contiene 97 observaciones independientes."}]
    quotes = {1: []}
    claim = {
        "texto": "Se publicaron 97 observaciones.",
        "evidencia": [{"id": 1, "cita": 1}],
    }
    assert _claim(claim, sources, quotes)[1] == [1]
    assert quotes[1] == [sources[0]["text"]]
    claim["evidencia"][0]["cita"] = 2
    with pytest.raises(ValueError):
        _claim(claim, sources, quotes)
