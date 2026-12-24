"""Local artisanal PDF / Markdown / TXT library extraction & chunking for Fairy (UNIT-06)."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

PDFTOTEXT_BIN = shutil.which("pdftotext")
TEXT_EXTENSIONS = {".md", ".markdown", ".txt", ".rst", ".csv", ".json", ".yaml", ".yml", ".py", ".qml", ".js", ".ts", ".css", ".html"}


def extract_pages(file_path: Path) -> list[tuple[int, str]]:
    """Extract (page_number, clean_text) pairs from a PDF or plain-text document."""
    ext = file_path.suffix.lower()
    if ext == ".pdf":
        if not PDFTOTEXT_BIN:
            raise RuntimeError("pdftotext (poppler) no está instalado en el sistema")
        proc = subprocess.run(
            [PDFTOTEXT_BIN, "-enc", "UTF-8", str(file_path), "-"], check=False,
            capture_output=True,
            text=True,
            timeout=45,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Error al leer PDF: {(proc.stderr or '').strip()[:200]}")
        raw_pages = proc.stdout.split("\x0c")
        pages: list[tuple[int, str]] = []
        for idx, page_txt in enumerate(raw_pages, start=1):
            cleaned = _normalize_text(page_txt)
            if cleaned:
                pages.append((idx, cleaned))
        return pages

    if ext in TEXT_EXTENSIONS:
        raw = file_path.read_text(encoding="utf-8", errors="replace")
        cleaned = _normalize_text(raw)
        if not cleaned:
            return []
        # Split long plain text into ~3500-char virtual sections for readable citations
        sections: list[tuple[int, str]] = []
        step = 3500
        for i in range(0, len(cleaned), step):
            part = cleaned[i : i + step].strip()
            if part:
                sections.append((i // step + 1, part))
        return sections

    raise RuntimeError(f"Formato no soportado ({ext}). Usa PDF, Markdown (.md) o TXT.")


def _normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_pages(
    pages: list[tuple[int, str]],
    chunk_size: int = 1100,
    overlap: int = 160,
    max_chunks: int = 400,
) -> list[dict[str, Any]]:
    """Split extracted pages into overlapping searchable chunks preserving exact page numbers."""
    chunks: list[dict[str, Any]] = []
    idx = 0
    for page_num, page_text in pages:
        if len(page_text) <= chunk_size:
            chunks.append({"page": page_num, "chunk_index": idx, "content": page_text})
            idx += 1
            if len(chunks) >= max_chunks:
                break
            continue

        start = 0
        while start < len(page_text) and len(chunks) < max_chunks:
            end = min(len(page_text), start + chunk_size)
            if end < len(page_text):
                # Prefer breaking at paragraph or sentence boundary
                nl = page_text.rfind("\n", start + int(chunk_size * 0.6), end)
                dot = page_text.rfind(". ", start + int(chunk_size * 0.6), end)
                cut = max(nl, dot + 1 if dot > 0 else -1)
                if cut > start + 200:
                    end = cut
            piece = page_text[start:end].strip()
            if piece:
                chunks.append({"page": page_num, "chunk_index": idx, "content": piece})
                idx += 1
            if end >= len(page_text):
                break
            start = max(end - overlap, start + 200)
    return chunks


def format_library_context(hits: list[dict[str, Any]], max_chars: int = 4200) -> str:
    """Format FTS5 library hits for injection into Fairy's prompt with exact page citations."""
    if not hits:
        return ""
    lines = ["[BIBLIOTECA LOCAL DE PDFs/DOCUMENTOS — CITA ARCHIVO Y PÁGINA AL USAR ESTA INFO]:"]
    used = 0
    for h in hits:
        header = f"- [{h['doc_name']} · p.{h['page']}]"
        body = (h.get("content") or "").strip()
        if len(body) > 950:
            body = body[:950] + "…"
        block = f"{header}\n  {body}"
        if used + len(block) > max_chars and used > 0:
            break
        lines.append(block)
        used += len(block)
    return "\n".join(lines)


def search_library_chunks(query: str, limit: int = 4) -> list[dict[str, Any]]:
    """Search the existing library index without creating an empty database."""
    import db

    if not db.DB_PATH.is_file():
        return []
    return db.search_library_chunks(query, limit=limit)
