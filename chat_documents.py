"""Bounded document validation and plain-text previews."""
import json
import re
import struct
import sys
import zlib
from contextlib import contextmanager
from html.parser import HTMLParser
from io import BytesIO
from pathlib import PurePosixPath
from selectors import EVENT_READ, DefaultSelector
from subprocess import PIPE, Popen, TimeoutExpired
from tempfile import TemporaryFile
from time import monotonic
from xml.parsers import expat
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from fastapi import HTTPException

LIMIT = 12000
TRUNCATED = "\n[Vista previa recortada.]"
OFFICE = {
    ".docx": ("word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"),
    ".pptx": ("ppt/presentation.xml", "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"),
    ".xlsx": ("xl/workbook.xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"),
}
XML_LIMIT = 2 * 1024 * 1024


@contextmanager
def archive(data):
    # Bound the central directory before ZipFile creates objects for its entries.
    end = data.rfind(b"PK\x05\x06", max(0, len(data) - 65557))
    if (not data.startswith((b"PK\x03\x04", b"PK\x05\x06"))
            or end < 0 or len(data) - end < 22):
        raise ValueError("ZIP inválido")
    disk, central_disk, entries, total, size, _, comment = struct.unpack_from("<HHHHIIH", data, end + 4)
    if (disk or central_disk or entries != total or total > 2048 or size > 512 * 1024
            or end + 22 + comment != len(data)
            or data[end - 20:end - 16] == b"PK\x06\x07"):
        raise ValueError("El ZIP supera los límites admitidos o usa ZIP64")
    with ZipFile(BytesIO(data)) as zipped:
        infos = zipped.infolist()
        if len(infos) != total or len(set(zipped.namelist())) != total:
            raise ValueError("Directorio ZIP inconsistente")
        if sum(info.file_size for info in infos) > 64 * 1024 * 1024:
            raise ValueError("Tamaño descomprimido excesivo")
        for info in infos:
            if (info.flag_bits & 1 or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or info.file_size > max(1024 * 1024, info.compress_size * 200)):
                raise ValueError("Entrada ZIP cifrada, incompatible o con compresión excesiva")
        yield zipped


def xml_member(zipped, name, start, end=None, characters=None):
    info = zipped.getinfo(name)
    if info.file_size > XML_LIMIT:
        raise ValueError("Parte XML demasiado grande")

    def reject(*args):
        raise ValueError("Declaración DTD no admitida")

    parser = expat.ParserCreate(namespace_separator=" ")
    parser.StartDoctypeDeclHandler = reject
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = characters
    with zipped.open(info) as stream:
        while chunk := stream.read(16384):
            parser.Parse(chunk, False)
        parser.Parse(b"", True)


def validate_document(ext, data, max_bytes):
    if len(data) > max_bytes:
        raise ValueError("Adjunto demasiado grande")
    if ext in OFFICE or ext == ".zip":
        with archive(data) as zipped:
            if ext in OFFICE:
                main, content_type = OFFICE[ext]
                if main not in zipped.namelist() or "[Content_Types].xml" not in zipped.namelist():
                    raise BadZipFile("Faltan partes requeridas del documento Office")
                matched = False

                def check(tag, attrs):
                    nonlocal matched
                    if (tag == "http://schemas.openxmlformats.org/package/2006/content-types Override"
                            and attrs.get("PartName") == "/" + main
                            and attrs.get("ContentType") == content_type):
                        matched = True

                xml_member(zipped, "[Content_Types].xml", check)
                if not matched:
                    raise ValueError("Tipo Office incompatible")
    elif ext == ".pdf":
        if not re.match(rb"%PDF-[0-9]\.[0-9]", data):
            raise ValueError("Encabezado PDF inválido")
    else:
        value = data.decode("utf-8-sig")
        if "\x00" in value:
            raise ValueError("Texto con bytes nulos")
        if ext == ".json":
            json.loads(value)


class Preview:
    def __init__(self):
        self.parts = []
        self.length = 0
        self.truncated = False

    def add(self, value):
        remaining = LIMIT - self.length
        if len(value) > remaining:
            self.truncated = True
        if value and remaining:
            self.parts.append(value[:remaining])
            self.length += min(remaining, len(value))

    def result(self):
        value = "".join(self.parts).strip()
        if self.truncated:
            return value[:LIMIT - len(TRUNCATED)] + TRUNCATED
        return value or "[Sin texto extraíble.]"


class VisibleHTML(HTMLParser):
    def __init__(self, preview):
        super().__init__()
        self.preview = preview
        self.hidden = None

    def handle_starttag(self, tag, attrs):
        if self.hidden is None:
            if tag in {"script", "style", "head", "template"}:
                self.hidden = tag
            elif tag in {"p", "div", "br", "li", "tr", "h1", "h2", "h3"}:
                self.preview.add("\n")

    def handle_endtag(self, tag):
        if self.hidden == tag:
            self.hidden = None

    def handle_data(self, data):
        if self.hidden is None:
            self.preview.add(data)


def office_preview(zipped, ext, preview):
    if ext == ".docx":
        names = [OFFICE[ext][0]]
    else:
        pattern = (r"ppt/slides/slide(\d+)\.xml" if ext == ".pptx"
                   else r"xl/worksheets/sheet(\d+)\.xml")
        names = sorted(
            (name for name in zipped.namelist() if re.fullmatch(pattern, name)),
            key=lambda name: (len(name), name),
        )

    strings = []
    if ext == ".xlsx" and "xl/sharedStrings.xml" in zipped.namelist():
        def start_string(tag, attrs):
            nonlocal active
            local = tag.rsplit(" ", 1)[-1]
            if local == "si":
                pieces.clear()
            if local == "t":
                active = True

        def end_string(tag):
            nonlocal active
            local = tag.rsplit(" ", 1)[-1]
            if local == "t":
                active = False
            if local == "si":
                strings.append("".join(pieces))

        pieces = []
        active = False
        xml_member(zipped, "xl/sharedStrings.xml", start_string, end_string,
                   lambda value: pieces.append(value) if active else None)

    remaining = 8 * 1024 * 1024
    for name in names:
        remaining -= zipped.getinfo(name).file_size
        if remaining < 0 or preview.truncated:
            preview.truncated = True
            break

        _office_part(zipped, name, strings, ext, preview)
        preview.add("\n")


def _office_part(zipped, name, strings, ext, preview):
    active = False
    shared = False
    pieces = []

    def start(tag, attrs):
        nonlocal active, shared
        local = tag.rsplit(" ", 1)[-1]
        if ext == ".xlsx" and local == "c":
            shared = attrs.get("t") == "s"
        if local == "t" or (ext == ".xlsx" and local == "v"):
            active = True
            pieces.clear()

    def end(tag):
        nonlocal active
        local = tag.rsplit(" ", 1)[-1]
        if active and local in {"t", "v"}:
            value = "".join(pieces)
            if local == "v" and shared:
                if not re.fullmatch(r"[0-9]{1,8}", value) or int(value) >= len(strings):
                    raise ValueError("Referencia a texto compartido inválida")
                value = strings[int(value)]
            preview.add(value)
            active = False
        if ext == ".xlsx" and local == "c":
            preview.add("\t")
        if local in {"p", "row"}:
            preview.add("\n")

    xml_member(zipped, name, start, end,
               lambda value: pieces.append(value) if active else None)


def pdf_preview(data, preview):
    with TemporaryFile() as source, TemporaryFile() as errors:
        source.write(data)
        source.seek(0)
        # Set limits in a fresh process without preexec_fn in the backend.
        launcher = """
import os
import resource
resource.setrlimit(resource.RLIMIT_AS, (384 << 20, 384 << 20))
resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))
os.execvp("pdftotext", ["pdftotext", "-enc", "UTF-8", "-nopgbrk", "-", "-"])
"""
        with Popen([sys.executable, "-I", "-S", "-c", launcher],
                   stdin=source, stdout=PIPE, stderr=errors) as process:
            deadline = monotonic() + 5
            output = bytearray()
            try:
                with DefaultSelector() as selector:
                    selector.register(process.stdout, EVENT_READ)
                    while len(output) <= LIMIT * 4:
                        if not selector.select(max(0, deadline - monotonic())):
                            raise ValueError("Tiempo de extracción PDF agotado")
                        chunk = process.stdout.read1(8192)
                        if not chunk:
                            break
                        output.extend(chunk)
                        if monotonic() >= deadline:
                            raise ValueError("Tiempo de extracción PDF agotado")
                if len(output) > LIMIT * 4:
                    preview.truncated = True
                elif process.wait(timeout=max(0, deadline - monotonic())):
                    errors.seek(0)
                    raise ValueError(errors.read(300).decode("utf-8", "replace").strip()
                                     or "pdftotext no pudo leer el PDF")
            finally:
                if process.poll() is None:
                    process.kill()
            preview.add(output.decode("utf-8", "replace"))


def describe(file, detect_mime, max_bytes):
    try:
        name, data = file["name"], file["content"]
        if len(data) > max_bytes:
            raise ValueError("Adjunto demasiado grande")
        mime = detect_mime(name, data)
        if mime.startswith("image/"):
            return "[Sin vista previa de texto para imágenes.]"
        ext = PurePosixPath(name).suffix.lower()
        preview = Preview()
        if ext in OFFICE or ext == ".zip":
            with archive(data) as zipped:
                if ext in OFFICE:
                    office_preview(zipped, ext, preview)
                else:
                    names = zipped.namelist()
                    for name in names[:100]:
                        preview.add(re.sub(r"[\x00-\x1f\x7f]", "?", name) + "\n")
                    preview.truncated |= len(names) > 100
        elif ext == ".pdf":
            pdf_preview(data, preview)
        elif ext == ".html":
            parser = VisibleHTML(preview)
            parser.feed(data.decode("utf-8-sig"))
            parser.close()
        else:
            preview.add(data.decode("utf-8" if ext == ".txt" else "utf-8-sig"))
        return preview.result()
    except (ValueError, OSError, KeyError, BadZipFile, expat.ExpatError, RuntimeError,
            HTTPException, TimeoutExpired, NotImplementedError, RecursionError, zlib.error) as exc:
        detail = getattr(exc, "detail", None) or str(exc) or type(exc).__name__
        return f"[Error al leer el adjunto: {str(detail)[:300]}]"
