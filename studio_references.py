"""Opt-in visual search. Deliver normalized local files and traceable sources."""

import asyncio
import json
import re
import unicodedata
from functools import lru_cache
from io import BytesIO
from urllib.parse import urlencode, urlsplit

from PIL import Image, ImageOps

from studio_skills import CATALOG, read_url

_CAP = 4
_slots = asyncio.Semaphore(3)


def query(text):
    match = re.fullmatch(
        r"(?:/ref(?:erencias)?\s+|(?:busca|mu[eé]strame|m[aá]nda(?:me)?|ens[eé]ñame|dame|quiero ver)\s+(?:\d+\s+)?(?:im[aá]genes(?: de referencia)?|fotos|referencias (?:visuales|de dise[ñn]o))\s+(?:de |para |sobre )?)(.+)",
        text.strip(),
        re.IGNORECASE,
    )
    if not match:
        return ""
    return match[1].strip(" .?!")[:160]


def normalize(s):
    return "".join(
        c
        for c in unicodedata.normalize("NFKD", s.lower())
        if not unicodedata.combining(c)
    )


def candidates(q):
    curated = CATALOG["images"]
    needle = normalize(q)
    codes = re.findall(r"\b[a-z][1-9]\b", needle)
    if codes:
        found = [x for x in curated if x["code"].lower() in codes]
    elif needle in {
        "ui",
        "interfaz",
        "interfaces",
        "swarm",
        "app",
        "diseno ui",
        "movil",
    }:
        found = [curated[i] for i in (0, 2, 3, 5)]
    else:
        found = [x for x in curated if needle in normalize(x["title"])]
    if found:
        for item in found:
            parts = item["url"].split("/")
            yield (
                item["url"],
                item["code"] + " · " + item["title"],
                "https://github.com/" + "/".join(parts[3:5]),
            )
        return
    url = "https://api.openverse.org/v1/images/?" + urlencode(
        {"q": q, "page_size": 7, "mature": "false"}
    )
    for i in json.loads(read_url(url, 320000)).get("results", []):
        if i.get("mature") or not re.fullmatch(r"[a-f0-9-]{36}", i.get("id", "")):
            continue
        credit = " · ".join(
            str(x)[:80]
            for x in [
                i.get("title"),
                i.get("creator"),
                i.get("license"),
                i.get("license_version"),
            ]
            if x
        )
        yield (
            f"https://api.openverse.org/v1/images/{i['id']}/thumb/",
            credit,
            f"https://openverse.org/image/{i['id']}",
        )


def normalized_image(url):
    u = urlsplit(url)
    if u.scheme != "https" or u.netloc not in {
        "raw.githubusercontent.com",
        "api.openverse.org",
    }:
        raise ValueError("Origen de imagen no permitido.")
    with Image.open(
        BytesIO(read_url(url, 6000000)), formats=["PNG", "JPEG", "WEBP"]
    ) as im:
        if im.width * im.height > 16_000_000 or min(im.size) < 40:
            raise ValueError("Resolución no admitida.")
        if im.mode == "P" and "transparency" in im.info:
            im = im.convert("RGBA")
        im.thumbnail((1440, 1440))
        pic = ImageOps.exif_transpose(im).convert("RGB")
        out = BytesIO()
        pic.save(out, "JPEG", quality=88)
        return out.getvalue()


_fixed = {item["code"]: item["url"] for item in CATALOG["images"]}


@lru_cache(maxsize=10)
def _original(code):
    return normalized_image(_fixed[code])


@lru_cache(maxsize=10)
def _thumb(code):
    with Image.open(BytesIO(_original(code))) as im:
        im.thumbnail((360, 360))
        out = BytesIO()
        im.save(out, "JPEG", quality=84)
        return out.getvalue()


async def sample(code, small):
    if code not in _fixed:
        return None
    async with _slots:
        try:
            return await asyncio.to_thread(_thumb if small else _original, code)
        except (OSError, ValueError, Image.DecompressionBombError):
            return None


async def search(q):
    try:
        items = await asyncio.to_thread(lambda: list(candidates(q)))
    except (ValueError, KeyError, OSError, TypeError):
        items = []

    async def fetch(entry):
        code = next((key for key, url in _fixed.items() if url == entry[0]), None)
        if code:
            return await sample(code, False)
        async with _slots:
            try:
                return await asyncio.to_thread(normalized_image, entry[0])
            except (ValueError, OSError, Image.DecompressionBombError):
                return None

    deliveries, sources, seen = [], [], set()
    for offset in range(0, len(items), _CAP):
        batch = items[offset : offset + _CAP]
        for (_, title, source), content in zip(
            batch, await asyncio.gather(*(fetch(e) for e in batch))
        ):
            if not content or content in seen:
                continue
            seen.add(content)
            deliveries.append(
                {
                    "name": f"Referencia-{len(deliveries) + 1}.jpg",
                    "content": content,
                    "media_type": "image/jpeg",
                }
            )
            sources.append({"title": title or "Openverse", "url": source})
            if len(deliveries) == _CAP:
                break
        if len(deliveries) == _CAP:
            break
    if not deliveries:
        raise RuntimeError(
            "No pude obtener referencias. Prueba otra búsqueda o elige una captura de la colección."
        )
    label = (
        "Referencia visual"
        if len(deliveries) == 1
        else f"{len(deliveries)} referencias visuales"
    )
    return (
        f"**{label}** · {q}\n\nToca una imagen para ampliarla o usarla en tu próximo mensaje.",
        deliveries,
        sources,
    )
