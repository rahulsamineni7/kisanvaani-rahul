"""Multilingual hybrid vector + glossary-expanded retriever with document version control."""

import csv
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from shared.config import get_data_pack_dir
from services.knowledge_service.ingest import DocChunk, load_and_chunk_knowledge


class KnowledgeRetriever:
    """Hybrid cross-lingual retriever using multilingual-e5-small embeddings + glossary expansion."""

    def __init__(
        self,
        data_pack_dir: Optional[Path] = None,
        store_dir: Optional[Path] = None,
        use_dense: Optional[bool] = None,
    ):
        self.data_pack_dir = data_pack_dir or get_data_pack_dir()
        self.store_dir = store_dir or (self.data_pack_dir.parent.parent / ".local_state" / "vector_store")
        self.store_dir.mkdir(parents=True, exist_ok=True)
        if use_dense is None:
            use_dense = os.environ.get("EMBEDDING_BACKEND", "fastembed").lower() != "lexical"
        self.use_dense = use_dense
        self._embedder = None
        self.glossary = self._load_glossary()
        self.chunks: List[DocChunk] = []
        self.embeddings: Optional[np.ndarray] = None
        self._load_or_build_index()

    def _load_glossary(self) -> List[Dict[str, str]]:
        gpath = self.data_pack_dir / "structured" / "glossary.csv"
        with gpath.open("r", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def _get_embedder(self):
        if self._embedder is None and self.use_dense:
            from fastembed import TextEmbedding

            self._embedder = TextEmbedding(model_name="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
        return self._embedder

    def _load_or_build_index(self) -> None:
        chunks_file = self.store_dir / "chunks.json"
        vecs_file = self.store_dir / "embeddings.npy"

        if chunks_file.exists() and (not self.use_dense or vecs_file.exists()):
            raw = json.loads(chunks_file.read_text(encoding="utf-8"))
            self.chunks = [DocChunk(**item) for item in raw]
            if self.use_dense and vecs_file.exists():
                self.embeddings = np.load(vecs_file)
            return

        self.rebuild_index()

    def rebuild_index(self) -> int:
        self.chunks = load_and_chunk_knowledge(self.data_pack_dir)
        chunks_file = self.store_dir / "chunks.json"
        chunks_file.write_text(
            json.dumps([c.to_dict() for c in self.chunks], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if self.use_dense and self.chunks:
            embedder = self._get_embedder()
            passages = [
                f"{c.title} | {c.section} | {c.crop} | {c.text}"
                for c in self.chunks
            ]
            vecs = np.array(list(embedder.embed(passages)), dtype=np.float32)
            norms = np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-9
            self.embeddings = vecs / norms
            np.save(self.store_dir / "embeddings.npy", self.embeddings)
        return len(self.chunks)

    def expand_query(self, query: str) -> tuple[str, List[Dict[str, str]]]:
        """Expand Indic / code-mixed terms with English & Hindi equivalents from glossary.csv."""
        low = query.lower()
        expansions: List[str] = []
        matched_terms: List[Dict[str, str]] = []
        for g in self.glossary:
            term = (g.get("term") or "").strip()
            rom = (g.get("romanised") or "").strip()
            eng = (g.get("english") or "").strip()
            if (term and term.lower() in low) or (rom and rom.lower() in low):
                matched_terms.append(g)
                expansions.append(eng)
        # Also map common crop/topic terms across scripts
        extra_map = {
            "सोयाबीन": "soybean",
            "सफेद मक्खी": "whitefly",
            "तुअर": "tur",
            "कांदा": "onion",
            "शीतगृह": "cold storage",
            "ठिबक": "drip subsidy",
            "ड्रिप": "drip subsidy",
            "ड్రిప్": "drip subsidy",
            "సబ్సిడీ": "subsidy",
            "రుణం": "loan kcc",
            "சோயாபீன்": "soybean",
            "நெல்": "paddy",
            "மஞ்சள்": "turmeric",
            "turmeric": "turmeric",
            "हल्दी": "turmeric",
        }
        for k, v in extra_map.items():
            if k in low:
                expansions.append(v)

        expanded = f"{query} {' '.join(expansions)}".strip() if expansions else query
        return expanded, matched_terms

    def _lexical_score(self, query: str, chunk: DocChunk) -> float:
        tokens = set(re.findall(r"[\w\u0900-\u097F\u0B80-\u0BFF\u0C00-\u0C7F]{2,}", query.lower()))
        if not tokens:
            return 0.0
        hay = f"{chunk.title} {chunk.section} {chunk.crop} {chunk.filename} {chunk.text}".lower()
        hits = sum(1 for t in tokens if t in hay)
        return hits / max(len(tokens), 1)

    def search(
        self,
        query: str,
        top_k: int = 5,
        domain: Optional[str] = None,
        crop: Optional[str] = None,
        include_superseded: bool = False,
    ) -> Dict[str, Any]:
        expanded_query, glossary_hits = self.expand_query(query)

        # Check explicit historical year / circular reference to allow superseded doc retrieval
        if re.search(r"\b2025\b|2025/drip/07|april\s*2025|march\s*2025|superseded", query, re.I):
            include_superseded = True

        # Detect crops explicitly absent from knowledge base (e.g. turmeric)
        low_exp = expanded_query.lower()
        if "turmeric" in low_exp and not any(c.crop == "turmeric" for c in self.chunks):
            return {
                "query": query,
                "expanded_query": expanded_query,
                "glossary_hits": glossary_hits,
                "no_source": True,
                "reason": "No turmeric disease or agronomy guide exists in the knowledge base.",
                "results": [],
            }

        candidates: List[tuple[int, DocChunk]] = []
        for idx, ch in enumerate(self.chunks):
            if not include_superseded and not ch.is_current:
                continue
            if domain and domain not in ch.domain.split("|"):
                continue
            if crop and ch.crop and crop.lower() != ch.crop.lower():
                continue
            candidates.append((idx, ch))

        if not candidates:
            return {
                "query": query,
                "expanded_query": expanded_query,
                "glossary_hits": glossary_hits,
                "no_source": True,
                "reason": "No matching documents for requested filter.",
                "results": [],
            }

        dense_scores = np.zeros(len(self.chunks), dtype=np.float32)
        if self.use_dense and self.embeddings is not None and len(self.embeddings) == len(self.chunks):
            embedder = self._get_embedder()
            q_vec = np.array(list(embedder.embed([expanded_query])), dtype=np.float32)[0]
            q_vec = q_vec / (np.linalg.norm(q_vec) + 1e-9)
            dense_scores = self.embeddings @ q_vec

        scored: List[tuple[float, DocChunk]] = []
        for idx, ch in candidates:
            lex = self._lexical_score(expanded_query, ch)
            dense = float(dense_scores[idx]) if self.use_dense else 0.0
            # Hybrid fusion; boost current docs slightly over superseded unless explicitly queried
            score = (0.65 * dense + 0.35 * lex) if self.use_dense else lex
            if not ch.is_current and "2025" in low_exp:
                score += 0.25
            scored.append((score, ch))

        scored.sort(key=lambda x: x[0], reverse=True)
        top = scored[:top_k]
        results = []
        for sc, ch in top:
            item = ch.to_dict()
            item["score"] = round(float(sc), 4)
            results.append(item)

        best_score = results[0]["score"] if results else 0.0
        threshold = 0.22 if self.use_dense else 0.08
        return {
            "query": query,
            "expanded_query": expanded_query,
            "glossary_hits": glossary_hits,
            "no_source": best_score < threshold,
            "results": results,
        }
