"""Exercise Fairy's PDF tools with real Poppler extraction and an isolated index."""
import shutil
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

import db
import ollama_ops
import pdf_ops


def _write_pdf(path: Path, pages: int = 8, text: str = "Page") -> Path:
    # Minimal, valid PDF with independent text on each page; no fixture dependencies.
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for number in range(1, pages + 1):
        page_id = len(objects) + 1
        kids.append(f"{page_id} 0 R")
        objects.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                        f"/Resources << /Font << /F1 3 0 R >> >> /Contents {page_id + 1} 0 R >>").encode())
        stream = f"BT /F1 12 Tf 72 720 Td ({text} {number}) Tj ET".encode()
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {pages} >>".encode()
    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        data.extend(f"{offset:010d} 00000 n \n".encode())
    data.extend((f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
                 f"startxref\n{xref}\n%%EOF\n").encode())
    path.write_bytes(data)
    return path


@pytest.fixture
def pdf(tmp_path):
    if not all(shutil.which(tool) for tool in ("pdfinfo", "pdftotext")):
        pytest.skip("Poppler is required for real PDF extraction")
    return _write_pdf(tmp_path / "manual.pdf")


def test_read_pdf_extracts_requested_pages(pdf):
    result = ollama_ops.execute_fairy_tool("read_pdf", {"path": str(pdf), "page_start": 2, "page_end": 3}, str(pdf.parent))
    assert result.startswith("Archivo: manual.pdf | Páginas totales: 8 | Mostrando: 2-3\n\n")
    assert "Page 2" in result and "Page 3" in result
    assert "Page 1" not in result and "Page 4" not in result
    assert "\x0c" not in result


def test_read_pdf_defaults_and_page_limits(pdf):
    execute = lambda args: ollama_ops.execute_fairy_tool("read_pdf", {"path": pdf.name, **args}, str(pdf.parent))
    assert "Mostrando: 1-3" in execute({})
    limited = execute({"page_start": 2, "page_end": 100})
    assert "Mostrando: 2-6" in limited
    assert "Page 6" in limited and "Page 7" not in limited
    assert "Mostrando: 7-8" in execute({"page_start": 7, "page_end": 99})
    for args in ({"page_start": 0}, {"page_start": 4, "page_end": 2},
                 {"page_start": 9, "page_end": 10}, {"page_start": "bad"}):
        assert execute(args).startswith("Error:")


def test_read_pdf_rejects_escape_symlink_and_non_pdf(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    outside = _write_pdf(tmp_path / "outside.pdf")
    (root / "escape.pdf").symlink_to(outside)
    (root / "notes.txt").write_text("not a PDF")
    run = Mock(side_effect=AssertionError("Rejected files must never reach Poppler"))
    monkeypatch.setattr(subprocess, "run", run)
    for path in ("../outside.pdf", str(outside), "escape.pdf", "missing.pdf", "notes.txt"):
        assert ollama_ops.execute_fairy_tool("read_pdf", {"path": path}, str(root)).startswith("Error:")
    run.assert_not_called()


def test_read_pdf_allows_home_library(pdf, tmp_path, monkeypatch):
    home = tmp_path / "home"
    library = home / ".config/eter-swarm/library"
    library.mkdir(parents=True)
    target = _write_pdf(library / "reference.pdf")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    project = tmp_path / "project"
    project.mkdir()
    result = ollama_ops.execute_fairy_tool("read_pdf", {"path": str(target)}, str(project))
    assert result.startswith("Archivo: reference.pdf")


def test_read_pdf_truncation_and_dependency_errors(pdf, monkeypatch):
    run = Mock(side_effect=[subprocess.CompletedProcess([], 0, "Pages: 8\n", ""),
                            subprocess.CompletedProcess([], 0, "x" * 9000, "")])
    monkeypatch.setattr(subprocess, "run", run)
    result = ollama_ops.execute_fairy_tool("read_pdf", {"path": pdf.name}, str(pdf.parent))
    assert result.endswith("x" * 5500 + "\n[Texto truncado]")
    run.side_effect = FileNotFoundError()
    assert "poppler" in ollama_ops.execute_fairy_tool("read_pdf", {"path": pdf.name}, str(pdf.parent))
    run.side_effect = subprocess.TimeoutExpired("pdfinfo", 15)
    assert "timed out" in ollama_ops.execute_fairy_tool("read_pdf", {"path": pdf.name}, str(pdf.parent))


@pytest.mark.parametrize(("requested", "expected"), [(0, 1), (4, 4), (99, 8), ("2", 2)])
def test_search_library_limits_and_citations(tmp_path, monkeypatch, requested, expected):
    search = Mock(return_value=[{"doc_name": "Manual.pdf", "page": 7, "content": "  Evidencia real.  "}])
    monkeypatch.setattr(pdf_ops, "search_library_chunks", search)
    result = ollama_ops.execute_fairy_tool("search_library", {"query": "evidencia", "limit": requested}, str(tmp_path))
    search.assert_called_once_with("evidencia", limit=expected)
    assert result == "[Manual.pdf · p.7] Evidencia real."


def test_search_library_real_index_and_empty_library(tmp_path, monkeypatch):
    db_path = tmp_path / "library.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    assert "no tiene coincidencias" in ollama_ops.execute_fairy_tool("search_library", {"query": "VRR"}, str(tmp_path))
    assert not db_path.exists()
    db.init_db(db_path, default_cwd=str(tmp_path))
    db.add_library_doc({"id": "manual", "name": "Monitor.pdf", "file_path": "Monitor.pdf", "pages": 3},
                       [{"page": 3, "chunk_index": 0, "content": "Configurar VRR en Hyprland."}], db_path=db_path)
    result = ollama_ops.execute_fairy_tool("search_library", {"query": "VRR"}, str(tmp_path))
    assert result == "[Monitor.pdf · p.3] Configurar VRR en Hyprland."
    assert "no tiene coincidencias" in ollama_ops.execute_fairy_tool("search_library", {"query": "inexistente"}, str(tmp_path))


def test_pdf_tools_are_exposed():
    names = {tool["function"]["name"] for tool in ollama_ops.LOCAL_TOOLS}
    assert {"read_pdf", "search_library"} <= names
    assert ollama_ops._exec_local_tool is ollama_ops.execute_fairy_tool


def test_pdf_documents_root_follows_home_and_relative_paths_stay_local(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    docs = tmp_path / "Documents"
    project = docs / "project"
    project.mkdir(parents=True)
    target = _write_pdf(docs / "reference.pdf")
    (project / "link.pdf").symlink_to(target)
    run = Mock(side_effect=[subprocess.CompletedProcess([], 0, "Pages: 8\n", ""),
                            subprocess.CompletedProcess([], 0, "example", "")])
    monkeypatch.setattr(subprocess, "run", run)
    for path in ("../reference.pdf", "link.pdf"):
        assert ollama_ops.execute_fairy_tool("read_pdf", {"path": path}, str(project)).startswith("Error:")
    run.assert_not_called()
    result = ollama_ops.execute_fairy_tool("read_pdf", {"path": str(target)}, str(project))
    assert result.startswith("Archivo: reference.pdf")
