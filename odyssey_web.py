"""Read-only research and isolated previews. Based on .eter's Odysseus App Preview."""

from __future__ import annotations

import asyncio
import base64
import http.client
import ipaddress
import json
import os
import socket
import ssl
import time
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit

import web_ops
import worker_tools

CAP = 2_000_000


def address(url):
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or not u.hostname
        or u.port not in (None, 443)
        or u.username is not None
        or u.password is not None
        or "\\" in url
        or any(ord(c) < 33 for c in url)
    ):
        raise ValueError("Usa una dirección HTTPS pública sin credenciales.")
    host = u.hostname.encode("idna").decode()
    # Resolve once and connect to this address, keeping SNI and certificate checks.
    if "%" in host:
        raise ValueError("Dirección no válida.")
    ips = [
        ipaddress.ip_address(r[4][0])
        for r in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ]
    if not ips or any(
        not a.is_global
        or a.is_multicast
        or a.is_reserved
        or (
            a.version == 6
            and (
                a.ipv4_mapped
                or a.sixtofour
                or a.teredo
                or a in ipaddress.ip_network("64:ff9b::/96")
            )
        )
        for a in ips
    ):
        raise ValueError("Solo se pueden visitar sitios públicos.")
    return (
        host,
        str(min(ips, key=lambda a: a.version)),
        urlunsplit(("", "", u.path or "/", u.query, "")),
    )


class Reader(HTMLParser):
    def __init__(self, url):
        super().__init__()
        self.url = url
        self.skip = 0
        self.title = []
        self.parts = []
        self.links = {}
        self.href = ""
        self.heading = False

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script", "noscript", "template", "svg"}:
            self.skip += 1
        if tag == "title":
            self.heading = True
        if tag == "a":
            href = dict(attrs).get("href") or ""
            self.href = (
                urljoin(self.url, href) if href and not href.startswith("#") else ""
            )

    def handle_endtag(self, tag):
        if tag in {"style", "script", "noscript", "template", "svg"}:
            self.skip = max(0, self.skip - 1)
        if tag == "title":
            self.heading = False
        if tag == "a":
            self.href = ""

    def handle_data(self, data):
        text = " ".join(data.split())
        if not text or self.skip:
            return
        (self.title if self.heading else self.parts).append(text)
        if (
            self.href.startswith("https://")
            and len(self.links) < 35
            and len(self.href) < 1800
        ):
            self.links.setdefault(self.href, text[:105])


def read_page(url):
    deadline = time.monotonic() + 14
    for _ in range(5):
        host, ip, path = address(url)
        if time.monotonic() > deadline:
            raise TimeoutError
        conn = http.client.HTTPSConnection(
            host, timeout=6, context=ssl.create_default_context()
        )
        conn._create_connection = lambda *args, ip=ip, **kw: socket.create_connection(
            (ip, 443), 6
        )
        try:
            conn.request(
                "GET",
                path,
                headers={
                    "User-Agent": "Mozilla/5.0 (compatible; EterReader/1.0)",
                    "Accept": "text/html,text/plain",
                },
            )
            res = conn.getresponse()
            if res.status in (301, 302, 303, 307, 308) and res.getheader("Location"):
                url = urljoin(url, res.getheader("Location"))
                continue
            if res.status >= 400:
                raise ValueError(f"El sitio devolvió HTTP {res.status}.")
            if res.headers.get_content_type() not in {
                "text/html",
                "text/plain",
                "application/xhtml+xml",
            }:
                raise ValueError("Solo se admiten páginas de texto o HTML.")
            data = bytearray()
            while len(data) < CAP:
                if time.monotonic() > deadline:
                    raise TimeoutError
                chunk = res.read1(min(65536, CAP - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
            html = data.decode(
                res.headers.get_content_charset() or "utf-8", errors="replace"
            )
            reader = Reader(url)
            reader.feed(html)
            return {
                "title": (" ".join(reader.title) or host)[:110],
                "url": url,
                "html": html,
                "text": " ".join(reader.parts)[:12000],
                "links": [{"url": k, "title": v} for k, v in reader.links.items()],
            }
        finally:
            conn.close()
    raise ValueError("Demasiadas redirecciones.")


def search(query):
    # General RSS results often match just one word in a technical query.
    site = next((w[5:].lower() for w in query.split() if w.lower().startswith("site:")), "")
    terms = keywords(" ".join(w for w in query.split() if not w.lower().startswith("site:")))

    def score(hit):
        heading = (hit["title"] + " " + hit["url"]).casefold()
        summary = hit.get("snippet", "").casefold()
        return sum(2 if word in heading else int(word in summary) for word in terms)

    rows = []
    try:
        url = "https://www.bing.com/search?" + urlencode({"format": "rss", "q": query})
        with urllib.request.urlopen(url, timeout=7) as response:
            xml = response.read(350000)
        if b"<!ENTITY" not in xml.upper():
            rows = [
                {
                    "title": item.findtext("title", "")[:150],
                    "url": item.findtext("link", ""),
                    "snippet": item.findtext("description", "")[:400],
                }
                for item in ET.fromstring(xml).findall("./channel/item")
            ]
    except (ET.ParseError, ValueError, OSError, http.client.HTTPException):
        pass
    rows = [hit for hit in rows if hit["url"].startswith("https://")]
    if site or not rows or (terms and max(map(score, rows)) < min(3, len(terms)) * 2):
        rows.extend(web_ops.search_web(query, 6))
    unique = {}
    for hit in sorted(rows, key=score, reverse=True):
        if not hit["url"].startswith("https://") or (terms and not score(hit)):
            continue
        try:
            host = urlsplit(hit["url"]).hostname
        except ValueError:
            continue
        if host and (not site or host == site or host.endswith("." + site)):
            unique.setdefault(hit["url"], hit)
    return list(unique.values())[:6]


def keywords(query):
    import re

    excluded = {"de", "un", "una", "en", "del", "con", "los", "para", "por", "que", "como", "las", "qué", "cómo", "sobre", "investiga", "busca", "acerca", "son", "cuál", "es", "the", "how", "with", "and", "about", "is", "on", "in", "of", "documentation", "documentación"}
    return list(
        dict.fromkeys(
            t
            for t in re.findall(r"\w+", query.casefold())
            if len(t) > 1 and t not in excluded
        )
    )


def supplement(query, terms):
    hits = web_ops._search_wikipedia_fallback(" ".join(terms) or query, 4)
    if set(terms).intersection(
        {
            "python",
            "node",
            "código",
            "open",
            "software",
            "github",
            "api",
            "programación",
            "rust",
            "linux",
            "repositorios",
            "framework",
            "npm",
            "javascript",
            "swift",
        }
    ):
        # Repository metadata is a fallback, only when the question is technical.
        try:
            url = "https://api.github.com/search/repositories?" + urlencode(
                {"q": " ".join(terms[:3]), "per_page": 4}
            )
            with urllib.request.urlopen(
                urllib.request.Request(url, headers={"User-Agent": "eter-swarm/1.0"}),
                timeout=6,
            ) as r:
                for h in json.loads(r.read(300000)).get("items", []):
                    hits.append(
                        {
                            "title": h["full_name"],
                            "url": h["html_url"],
                            "snippet": h["description"] or "",
                        }
                    )
        except (KeyError, ValueError, OSError):
            pass
    return hits


async def gather(query):
    direct = query.startswith("https://")
    terms = [] if direct else keywords(query)

    def score(s):
        t = s.casefold()
        return sum(1 for k in terms if k in t)

    def rank(hit):
        return score(hit["title"] + " " + hit["url"]) * 2 + score(
            hit.get("snippet", "")
        )

    if direct:
        hits = [{"url": query, "title": query}]
    else:
        hits = await asyncio.wait_for(asyncio.to_thread(search, query), 42)
        if terms and sum(rank(h) >= min(4, len(terms) * 2) for h in hits) < 3:
            extra = await asyncio.wait_for(
                asyncio.to_thread(supplement, query, terms), 24
            )
            hits.extend(extra)
    urls = []
    counts = {}
    for hit in sorted(hits, key=rank, reverse=True):
        url = hit["url"]
        if not url.startswith("https://") or url in urls or (terms and not rank(hit)):
            continue
        host = urlsplit(url).hostname
        if counts.get(host, 0) >= 2:
            continue
        counts[host] = counts.get(host, 0) + 1
        urls.append(url)
        if len(urls) == 6:
            break

    async def read(url):
        try:
            return await asyncio.wait_for(asyncio.to_thread(read_page, url), 16)
        except (ValueError, LookupError, OSError, http.client.HTTPException):
            return None

    pages = await asyncio.gather(*(read(u) for u in urls))
    sources = {}
    for page in pages:
        if page and len(page["text"]) > 100:
            text = page["text"]
            # Extract the most relevant passage instead of navigation and cookie banners.
            chunk = max(
                (text[i : i + 2400] for i in range(0, len(text), 1200)), key=score
            )
            if not terms or score(page["title"] + " " + chunk):
                sources[page["url"]] = (page["title"], chunk, "página leída")
    for hit in hits:
        if hit["url"] in urls and hit.get("snippet"):
            sources.setdefault(
                hit["url"],
                (hit["title"], hit["snippet"][:400], "extracto del buscador"),
            )
    if not sources:
        raise ValueError(
            "Sin fuentes relevantes. Prueba otra consulta o una dirección HTTPS."
        )
    rows = [{"url": k, "title": v[0], "text": v[1], "type": v[2]} for k, v in sources.items()]
    return sorted(
        rows,
        key=lambda r: (
            score(r["title"] + " " + r["text"]),
            r["type"] == "página leída",
        ),
        reverse=True,
    )[:4]


async def capture(project, previews, device, url, state=None):
    root = Path(project["cwd"]).expanduser().resolve()
    payload = {"device": device}
    if url:
        payload["page"] = await asyncio.wait_for(asyncio.to_thread(read_page, url), 18)
    elif root == worker_tools.STUDIO:
        payload.update(root=str(root / "static"), state=state)
    else:
        live = next(
            (
                v
                for v in previews.values()
                if v.get("running")
                and Path(v["cwd"]).resolve() == root
                and 8101 <= int(v["port"]) <= 8199
            ),
            None,
        )
        if live:
            payload.update(port=int(live["port"]))
        else:
            for candidate in (
                root / "dist",
                root / "build",
                root,
                root / "public",
                root / "static",
            ):
                if (
                    candidate / "index.html"
                ).is_file() and candidate.resolve().is_relative_to(root):
                    payload.update(root=str(candidate.resolve()))
                    break
            else:
                raise ValueError(
                    "Inicia una vista previa del proyecto o proporciona una URL HTTPS."
                )
    home = worker_tools.TOOL_HOME
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "NODE_PATH": str(home / "node_modules"),
        "PLAYWRIGHT_BROWSERS_PATH": str(home / "browsers"),
        "HOME": str(Path.home()),
    }
    node = home / "node_modules/.bin/node"
    process = await asyncio.create_subprocess_exec(
        str(node) if node.exists() else "node",
        str(worker_tools.STUDIO / "tools/odyssey_capture.cjs"),
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        stdout, _ = await asyncio.wait_for(
            process.communicate(json.dumps(payload).encode()), 25
        )
    finally:
        if process.returncode is None:
            import signal

            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()
    if process.returncode or not stdout:
        raise ValueError(
            "La vista previa no respondió. Comprueba el proyecto y Chromium."
        )
    info = json.loads(stdout)
    png = base64.b64decode(info.pop("png"), validate=True)
    if url:
        page = payload["page"]
        info.update(text=page["text"][:4000], links=page["links"], title=page["title"])
    else:
        info.update(title=project["name"][:90], links=[])
    info["title"] += " · " + ("390 × 844" if device == "mobile" else "1280 × 800")
    return png, info
