"""Tests for Knowledge Service OCR, version control, and cross-lingual retrieval."""

import os
import pytest

os.environ["EMBEDDING_BACKEND"] = "lexical"

from services.knowledge_service.retriever import KnowledgeRetriever


@pytest.fixture(scope="module")
def retriever(tmp_path_factory):
    store_dir = tmp_path_factory.mktemp("vector_store")
    return KnowledgeRetriever(store_dir=store_dir, use_dense=False)


def test_current_drip_circular_excludes_2025_by_default(retriever):
    res = retriever.search("How much drip subsidy for marginal farmers?", domain="schemes")
    filenames = [r["filename"] for r in res["results"]]
    assert "drip_subsidy_circular_2026.pdf" in filenames
    assert "drip_subsidy_circular_2025_scanned.pdf" not in filenames


def test_historical_query_retrieves_ocr_2025_circular(retriever):
    res = retriever.search("What did the drip subsidy circular of April 2025 say?", domain="schemes")
    assert any(r["filename"] == "drip_subsidy_circular_2025_scanned.pdf" and r["ocr_used"] for r in res["results"])
    combined = " ".join(r["text"] for r in res["results"])
    assert "45%" in combined and "55,000" in combined


def test_turmeric_triggers_no_source(retriever):
    res = retriever.search("My turmeric leaves have spots")
    assert res["no_source"] is True
