"""FastAPI microservice for document OCR, vector indexing, and cross-lingual search."""

import os
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI
from pydantic import BaseModel

from shared.config import get_data_pack_dir
from services.knowledge_service.retriever import KnowledgeRetriever

app = FastAPI(title="KisanVaani Knowledge Service", version="1.0.0")

_store_dir = Path(os.environ.get("VECTOR_STORE_DIR", str(get_data_pack_dir().parent.parent / ".local_state" / "vector_store")))
retriever = KnowledgeRetriever(data_pack_dir=get_data_pack_dir(), store_dir=_store_dir)


class SearchRequest(BaseModel):
    query: str
    top_k: int = 5
    domain: Optional[str] = None
    crop: Optional[str] = None
    include_superseded: bool = False


@app.get("/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": "knowledge-service",
        "chunks_indexed": len(retriever.chunks),
        "dense_enabled": retriever.use_dense,
    }


@app.post("/search")
def search(req: SearchRequest) -> Dict[str, Any]:
    return retriever.search(
        query=req.query,
        top_k=req.top_k,
        domain=req.domain,
        crop=req.crop,
        include_superseded=req.include_superseded,
    )


@app.get("/documents")
def list_documents() -> Dict[str, Any]:
    seen = {}
    for c in retriever.chunks:
        if c.doc_id not in seen:
            seen[c.doc_id] = {
                "doc_id": c.doc_id,
                "filename": c.filename,
                "title": c.title,
                "language": c.language,
                "domain": c.domain,
                "version": c.version,
                "effective_from": c.effective_from,
                "is_current": c.is_current,
                "superseded_by": c.superseded_by,
                "ocr_used": c.ocr_used,
            }
    return {"documents": list(seen.values())}


@app.post("/reindex")
def reindex() -> Dict[str, Any]:
    count = retriever.rebuild_index()
    return {"status": "reindexed", "chunks_indexed": count}
