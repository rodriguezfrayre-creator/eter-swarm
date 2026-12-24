"""Knowledge base and local PDF/text library routes."""

import asyncio
import base64
import re
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from models import KnowledgeCreateReq, KnowledgeLearnReq


class LibraryUploadReq(BaseModel):
    filename: str = Field(..., min_length=1)
    data_url: str = Field(..., min_length=1)


def build_router(srv: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/knowledge")
    async def api_knowledge_list() -> dict[str, Any]:
        return {"entries": srv.db.list_knowledge_entries(60)}

    @router.post("/api/knowledge")
    async def api_knowledge_add(req: KnowledgeCreateReq) -> dict[str, Any]:
        entry = srv.hub.save_consolidated_knowledge(
            topic=req.topic,
            summary=req.summary,
            sources=req.sources,
            tags=req.tags,
            origin=req.origin,
        )
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True, "entry": entry}

    @router.post("/api/knowledge/learn")
    async def api_knowledge_learn(req: KnowledgeLearnReq) -> dict[str, Any]:
        """One-click web research + synthesize + persist into Fairy's knowledge base."""
        topic = req.topic.strip()
        loop = asyncio.get_running_loop()
        web_ctx = await loop.run_in_executor(None, srv.web_ops.gather_web_context, topic, "always", 5)
        sources = web_ctx.get("sources") or []
        if not sources:
            raise HTTPException(status_code=502, detail="No se encontraron fuentes web para ese tema.")

        grounding = srv.web_ops.format_fairy_grounding([], sources)
        summary_text = ""
        if any(s.get("provider") == "ollama" for s in srv.hub.config["slots"]) and not srv.ollama_ops.is_game_mode_active():
            models = srv.ollama_ops.list_local_models()
            if models:
                model_name = models[0]["slug"]

                def _synth() -> str:
                    buf = []
                    for piece, _ in srv.ollama_ops.stream_ollama_chat(
                        model=model_name,
                        prompt=(
                            f"Sintetiza en español (4-6 viñetas concretas, con datos, versiones y fechas reales) "
                            f"lo más importante y actualizado sobre: {topic}. Cita fuentes como [1], [2]."
                        ),
                        system_prompt=f"Eres Fairy Local actualizando tu base de conocimiento.\n\n{grounding}",
                    ):
                        if piece:
                            buf.append(piece)
                    return "".join(buf).strip()

                try:
                    summary_text = await loop.run_in_executor(None, _synth)
                except Exception:  # noqa: BLE001 - keep the partial synthesis when a provider fails
                    summary_text = ""
        if not summary_text:
            summary_text = "\n".join(f"- **{s['title']}**: {s['snippet']} ({s['url']})" for s in sources[:4])

        entry = srv.hub.save_consolidated_knowledge(
            topic=topic[:120],
            summary=summary_text[:1500],
            sources=sources[:6],
            tags="web,learn,fairy",
            origin="learn-web",
        )
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True, "entry": entry}

    @router.delete("/api/knowledge/{entry_id}")
    async def api_knowledge_delete(entry_id: str) -> dict[str, Any]:
        srv.db.delete_knowledge_entry(entry_id)
        srv.web_ops.sync_knowledge_markdown(srv.db.list_knowledge_entries(80), srv.docs_ops.KNOWLEDGE_FILE)
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True}

    @router.get("/api/library")
    async def api_library_list() -> dict[str, Any]:
        return {"docs": srv.db.list_library_docs()}

    @router.post("/api/library/upload")
    async def api_library_upload(req: LibraryUploadReq) -> dict[str, Any]:
        srv.ensure_dirs()
        raw_name = Path(req.filename).name
        safe_name = re.sub(r"[^a-zA-Z0-9._ -]+", "_", raw_name).strip() or "documento.pdf"
        ext = Path(safe_name).suffix.lower()
        if ext != ".pdf" and ext not in srv.pdf_ops.TEXT_EXTENSIONS:
            raise HTTPException(status_code=400, detail=f"Formato no soportado ({ext}). Usa PDF, Markdown (.md) o TXT.")

        b64_part = req.data_url.split(",", 1)[1] if "," in req.data_url else req.data_url
        try:
            raw_bytes = base64.b64decode(b64_part)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Contenido base64 inválido") from exc
        if len(raw_bytes) > 25 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Archivo demasiado grande (máximo 25 MB)")

        doc_id = f"doc-{uuid.uuid4().hex[:10]}"
        dest = srv.LIBRARY_DIR / f"{doc_id}_{safe_name}"
        dest.write_bytes(raw_bytes)

        try:
            pages = await asyncio.get_running_loop().run_in_executor(None, srv.pdf_ops.extract_pages, dest)
            chunks = srv.pdf_ops.chunk_pages(pages)
        except Exception as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if not chunks:
            dest.unlink(missing_ok=True)
            raise HTTPException(
                status_code=400,
                detail="No se pudo extraer texto legible del documento (si es PDF escaneado, necesita OCR).",
            )

        rec = srv.db.add_library_doc(
            {
                "id": doc_id,
                "name": safe_name,
                "file_path": str(dest),
                "pages": len(pages),
                "size_bytes": len(raw_bytes),
            },
            chunks,
        )
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True, "doc": rec}

    @router.delete("/api/library/{doc_id}")
    async def api_library_delete(doc_id: str) -> dict[str, Any]:
        removed = srv.db.delete_library_doc(doc_id)
        if removed and removed.get("file_path"):
            try:
                Path(removed["file_path"]).unlink(missing_ok=True)
            except OSError:
                pass
        await srv.hub.broadcast({"type": "state", "state": srv.hub.snapshot()})
        return {"ok": True}

    @router.get("/api/library/search")
    async def api_library_search(q: str = "", limit: int = 5) -> dict[str, Any]:
        return {"hits": srv.db.search_library_chunks(q, limit=min(max(1, limit), 15))}

    return router
