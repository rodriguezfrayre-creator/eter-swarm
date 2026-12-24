"""Live Web Search, URL Reader & Self-Updating Knowledge Grounding for UNIT-06 · Fairy Local."""
from __future__ import annotations

import datetime as _dt
import json
import logging
import re
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

try:
    from ddgs import DDGS
except ImportError:  # pragma: no cover
    DDGS = None  # type: ignore[assignment]

try:
    from lxml import etree as lxml_etree
    from lxml import html as lxml_html
except ImportError:  # pragma: no cover
    lxml_html = None  # type: ignore[assignment]

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+", re.IGNORECASE)

# Words that strongly signal the user wants live web lookup in 'auto' mode
WEB_TRIGGERS = (
    "busca",
    "buscar",
    "investiga",
    "investigar",
    "googlea",
    "en internet",
    "en la web",
    "noticias",
    "noticia",
    "hoy",
    "ayer",
    "actualidad",
    "reciente",
    "recientes",
    "novedades",
    "ultima version",
    "última versión",
    "version actual",
    "versión actual",
    "latest",
    "release",
    "changelog",
    "precio",
    "cuanto cuesta",
    "cuánto cuesta",
    "clima",
    "quien gano",
    "quién ganó",
    "estreno",
    "lanzamiento",
    "actualiza tu conocimiento",
    "actualizar conocimiento",
    "aprende sobre",
    "que paso",
    "qué pasó",
    "2025",
    "2026",
    "2027",
)

NEWS_HINTS = (
    "noticias",
    "noticia",
    "hoy",
    "ayer",
    "actualidad",
    "reciente",
    "que paso",
    "qué pasó",
    "novedades",
    "lanzamiento",
    "estreno",
)

STOPWORDS = {
    "de", "la", "el", "en", "y", "a", "que", "los", "las", "un", "una", "por", "con",
    "para", "es", "del", "al", "se", "lo", "como", "mas", "más", "pero", "su", "sus",
    "o", "si", "no", "me", "te", "tu", "mi", "le", "les", "nos", "sobre", "the", "and",
    "for", "with", "that", "this", "from", "what", "when", "how", "who", "are", "was",
    "hola", "fairy", "busca", "buscar", "investiga", "web", "internet", "dime", "cual",
    "cuál", "puede", "puedes", "actualiza", "conocimiento", "aprende",
}


def _strip_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFD", text or "") if unicodedata.category(ch) != "Mn"
    )


def _tokenize(text: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9#+._-]+", " ", _strip_accents(text).lower())
    return {tok for tok in cleaned.split() if len(tok) >= 3 and tok not in STOPWORDS}


def extract_urls(text: str, limit: int = 2) -> list[str]:
    found = URL_RE.findall(text or "")
    out: list[str] = []
    for u in found:
        u = u.rstrip(".,;:!?)")
        if u not in out:
            out.append(u)
        if len(out) >= limit:
            break
    return out


def parse_chat_command(raw_message: str) -> tuple[str, str]:
    """Return (command, body) where command is '', 'web', or 'learn'."""
    msg = (raw_message or "").strip()
    low = msg.lower()
    if low.startswith("/web "):
        return "web", msg[5:].strip()
    if low.startswith("/aprender "):
        return "learn", msg[10:].strip()
    if low.startswith("/learn "):
        return "learn", msg[7:].strip()
    return "", msg


def should_search_web(prompt: str, web_mode: str = "auto") -> tuple[bool, str, bool]:
    """Decide whether to perform live web search.

    Returns (do_search, search_query, force_learn).
    """
    cmd, body = parse_chat_command(prompt)
    if cmd == "web":
        return bool(body), body, False
    if cmd == "learn":
        return bool(body), body, True

    mode = (web_mode or "auto").lower()
    if mode == "off":
        return False, "", False

    clean = body.strip()
    if not clean:
        return False, "", False

    if mode == "always":
        return True, _clean_search_query(clean), False

    # Auto mode: trigger on URLs or explicit temporal/web research signals
    if extract_urls(clean):
        return True, _clean_search_query(clean), False

    norm = _strip_accents(clean).lower()
    force_learn = any(
        k in norm for k in ("actualiza tu conocimiento", "actualizar conocimiento", "aprende sobre", "recuerda esto")
    )
    if any(trigger in norm for trigger in WEB_TRIGGERS):
        return True, _clean_search_query(clean), force_learn
    return False, "", False


def _clean_search_query(prompt: str) -> str:
    """Distill a concise web query from a user prompt (strip chat history headers & filler)."""
    text = prompt.strip()
    if "Mensaje actual del usuario:" in text:
        text = text.split("Mensaje actual del usuario:")[-1].strip()
    text = URL_RE.sub("", text).strip()
    text = re.sub(
        r"^(?:hola\s+fairy[,!.\s]*|fairy[,!.\s]*|por\s+favor[,.\s]*|busca(?:me)?\s+(?:en\s+(?:la\s+web|internet)\s+)?|investiga(?:me)?\s+(?:sobre\s+)?|googlea\s+|actualiza\s+tu\s+conocimiento\s+(?:sobre|de)\s+|aprende\s+sobre\s+)",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()
    return text[:200]


def _search_wikipedia_fallback(query: str, max_results: int = 3) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for lang in ("es", "en"):
        if len(out) >= max_results:
            break
        try:
            url = f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
                {"action": "query", "list": "search", "srsearch": query, "format": "json", "srlimit": max_results}
            )
            req = urllib.request.Request(url, headers={"User-Agent": "eter-swarm/1.0"})
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            for item in (data.get("query") or {}).get("search") or []:
                title = item.get("title") or ""
                snippet = re.sub(r"<[^>]+>", "", item.get("snippet") or "").strip()
                href = f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
                out.append({"title": title, "url": href, "snippet": snippet, "source": f"wikipedia-{lang}"})
                if len(out) >= max_results:
                    break
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return out


def search_web(query: str, max_results: int = 5) -> list[dict[str, str]]:
    """Run multi-engine web search (Google -> Brave -> Bing -> Wikipedia fallback)."""
    q = (query or "").strip()
    if not q:
        return []

    results: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    def _add(title: str, url: str, snippet: str, source: str) -> None:
        u = (url or "").strip()
        if not u.startswith(("https://", "http://")) or u in seen_urls:
            return
        seen_urls.add(u)
        results.append(
            {
                "title": (title or u).strip()[:160],
                "url": u,
                "snippet": re.sub(r"\s+", " ", (snippet or "")).strip()[:420],
                "source": source,
            }
        )

    if DDGS is not None:
        norm = _strip_accents(q).lower()
        want_news = any(k in norm for k in NEWS_HINTS)
        if want_news:
            try:
                for item in DDGS(timeout=7).news(q, max_results=min(3, max_results)):
                    date_str = item.get("date") or ""
                    body = item.get("body") or ""
                    if date_str:
                        body = f"[{date_str[:10]}] {body}"
                    _add(item.get("title", ""), item.get("url", ""), body, item.get("source") or "news")
            except Exception:  # noqa: BLE001 - fall back to the next search engine
                logging.getLogger(__name__).debug("News backend unavailable")

        for backend in ("google", "brave", "bing"):
            if len(results) >= max_results:
                break
            try:
                rows = list(DDGS(timeout=7).text(q, max_results=max_results, backend=backend))
                for item in rows:
                    _add(
                        item.get("title", ""),
                        item.get("href") or item.get("url") or "",
                        item.get("body") or item.get("snippet") or "",
                        backend,
                    )
                    if len(results) >= max_results:
                        break
            except Exception:  # noqa: BLE001 - fall back to the next search engine
                logging.getLogger(__name__).debug("Search backend unavailable")

    if not results:
        for item in _search_wikipedia_fallback(q, max_results=max_results):
            _add(item["title"], item["url"], item["snippet"], item["source"])

    return results[:max_results]


def fetch_url_text(url: str, max_chars: int = 2400) -> dict[str, str] | None:
    """Fetch a webpage and extract clean readable text (zero JS/CSS clutter)."""
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "es-ES,es;q=0.9,en;q=0.8"},
        )
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            raw = resp.read(220_000).decode("utf-8", errors="replace")
    except (OSError, ValueError):
        return None

    title = url
    text = raw
    if "html" in ctype or "<html" in raw[:500].lower():
        if lxml_html is not None:
            try:
                doc = lxml_html.fromstring(raw)
                t_el = doc.xpath("//title/text()")
                if t_el:
                    title = re.sub(r"\s+", " ", t_el[0]).strip()[:160]
                for bad in doc.xpath("//script|//style|//noscript|//svg|//nav|//footer|//header"):
                    parent = bad.getparent()
                    if parent is not None:
                        parent.remove(bad)
                text = doc.text_content()
            except (ValueError, TypeError, lxml_etree.LxmlError):
                text = re.sub(r"<[^>]+>", " ", raw)
        else:
            m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.IGNORECASE | re.DOTALL)
            if m:
                title = re.sub(r"\s+", " ", m.group(1)).strip()[:160]
            text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
            text = re.sub(r"<[^>]+>", " ", text)

    clean_text = re.sub(r"\s+", " ", text).strip()[:max_chars]
    if not clean_text:
        return None
    return {"title": title, "url": url, "snippet": clean_text, "source": "url-fetch"}


def gather_web_context(prompt: str, web_mode: str = "auto", max_results: int = 5) -> dict[str, Any]:
    """Run web search and/or fetch pasted URLs for Fairy."""
    do_search, query, force_learn = should_search_web(prompt, web_mode=web_mode)
    urls = extract_urls(prompt, limit=2)
    sources: list[dict[str, str]] = []

    for u in urls:
        fetched = fetch_url_text(u)
        if fetched:
            sources.append(fetched)

    if do_search and query:
        for item in search_web(query, max_results=max_results):
            if all(s["url"] != item["url"] for s in sources):
                sources.append(item)

    return {
        "searched": bool(sources) or (do_search and bool(query)),
        "query": query or (urls[0] if urls else ""),
        "force_learn": force_learn,
        "sources": sources[:6],
    }


def recall_knowledge(entries: list[dict[str, Any]], query: str, limit: int = 4) -> list[dict[str, Any]]:
    """Score saved knowledge entries by keyword overlap + ACE rules + A-MEM Zettelkasten links."""
    if not entries:
        return []
    q_tokens = _tokenize(query)
    if not q_tokens:
        return entries[: min(2, limit)]

    scored: list[tuple[float, dict[str, Any]]] = []
    for idx, item in enumerate(entries):
        tags_l = (item.get("tags") or "").lower()
        haystack = f"{item.get('topic', '')} {tags_l} {item.get('summary', '')}"
        e_tokens = _tokenize(haystack)
        overlap = len(q_tokens & e_tokens)
        is_rule = "regla" in tags_l or "ace" in tags_l
        if overlap > 0 or is_rule:
            topic_hits = len(q_tokens & _tokenize(item.get("topic", "")))
            score = overlap + topic_hits * 1.5 + (1.2 if is_rule else 0.0) + max(0.0, 0.3 - idx * 0.01)
            scored.append((score, item))

    scored.sort(key=lambda x: x[0], reverse=True)
    picked = [item for _, item in scored[:limit]]

    # A-MEM Zettelkasten 1-hop link expansion if room remains
    if picked and len(picked) < limit:
        picked_ids = {p.get("id") for p in picked}
        by_topic = {(e.get("topic") or "").lower(): e for e in entries}
        for p in list(picked):
            for linked_topic in (p.get("links") or []):
                cand = by_topic.get(linked_topic.lower())
                if cand and cand.get("id") not in picked_ids:
                    picked.append(cand)
                    picked_ids.add(cand.get("id"))
                    if len(picked) >= limit:
                        break
            if len(picked) >= limit:
                break
    return picked[:limit]


def format_fairy_grounding(
    recalled: list[dict[str, Any]],
    web_sources: list[dict[str, str]],
    now: _dt.datetime | None = None,
) -> str:
    """Build a crisp, token-efficient grounding block injected into Fairy's system prompt."""
    dt = now or _dt.datetime.now()
    months = (
        "enero", "febrero", "marzo", "abril", "mayo", "junio",
        "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
    )
    date_label = f"{dt.day} de {months[dt.month - 1]} de {dt.year}"
    parts: list[str] = [f"Fecha actual real del sistema: {date_label}."]

    if recalled:
        lines = ["[CONOCIMIENTO ACTUALIZADO DE FAIRY (memoria persistente)]"]
        for item in recalled:
            ts = _dt.datetime.fromtimestamp(item.get("updated_at") or dt.timestamp()).strftime("%Y-%m-%d")
            lines.append(f"- [{ts}] {item.get('topic', 'Dato')}: {(item.get('summary') or '')[:320]}")
        parts.append("\n".join(lines))

    if web_sources:
        lines = [
            "[RESULTADOS WEB EN VIVO — úsalos para responder con datos actualizados y cita como [1], [2], etc. No inventes fechas ni enlaces fuera de estas fuentes]"
        ]
        for idx, src in enumerate(web_sources, start=1):
            lines.append(f"[{idx}] {src.get('title', '')} — {src.get('url', '')}\n    {src.get('snippet', '')}")
        parts.append("\n".join(lines))

    return "\n\n".join(parts)


def build_knowledge_markdown(entries: list[dict[str, Any]]) -> str:
    """Render all persisted knowledge entries to a clean Markdown file (KNOWLEDGE.md)."""
    lines = [
        "# Base de Conocimiento Actualizada de Fairy (`KNOWLEDGE.md`)",
        "",
        "> Memoria viva de `UNIT-06 · Fairy Local`. Se actualiza automáticamente cuando investiga en la web o cuando guardas un dato desde Chat Estudio (`/aprender <tema>` o botón **Guardar en conocimiento**).",
        "",
    ]
    if not entries:
        lines.append("_Aún no hay entradas aprendidas. Usa `/aprender <tema>` o activa Web en Chat Estudio._\n")
        return "\n".join(lines)

    for item in entries:
        ts = _dt.datetime.fromtimestamp(item.get("updated_at") or 0).strftime("%Y-%m-%d %H:%M")
        origin = item.get("origin") or "web"
        revs = int(item.get("revisions") or 1)
        lines.append(f"## {item.get('topic', 'Sin tema')}")
        lines.append(f"- **Actualizado:** `{ts}` · **Origen:** `{origin}` · **Revisión:** `v{revs}`")
        if item.get("tags"):
            lines.append(f"- **Etiquetas:** `{item['tags']}`")
        if item.get("links"):
            lines.append(f"- **Relacionado (A-MEM):** {', '.join(f'`{lnk}`' for lnk in item['links'][:4])}")
        lines.append("")
        lines.append((item.get("summary") or "").strip())
        sources = item.get("sources") or []
        if sources:
            lines.append("")
            lines.append("**Fuentes:**")
            for s in sources[:5]:
                t = s.get("title") or s.get("url") or "Fuente"
                u = s.get("url") or ""
                if u:
                    lines.append(f"- [{t}]({u})")
        lines.append("")
    return "\n".join(lines)


def sync_knowledge_markdown(entries: list[dict[str, Any]], target_path: Path) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(build_knowledge_markdown(entries), encoding="utf-8")
