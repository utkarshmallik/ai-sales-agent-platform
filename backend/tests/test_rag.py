"""RAG tests. Retrieval needs Postgres with ingested docs (POST /admin/ingest)."""

import pytest

from app.db import SessionLocal
from app.rag import chunk_text, retrieve


@pytest.mark.parametrize("k", [1, 3, 5])
def test_retrieve_returns_k_chunks_nearest_first(k):
    with SessionLocal() as db:
        chunks = retrieve(db, "how much is the pro plan", k=k)

    assert len(chunks) == k
    distances = [c["distance"] for c in chunks]
    assert distances == sorted(distances)         # nearest (smallest distance) first


def test_pricing_question_finds_pricing_doc():
    with SessionLocal() as db:
        top = retrieve(db, "how much is the pro plan", k=1)[0]
    assert top["doc_name"] == "pricing.md"
    assert "$49" in top["chunk_text"]


def test_chunks_respect_size_and_overlap():
    text = " ".join(f"word{i}" for i in range(400))  # ~3,000 characters
    chunks = chunk_text(text, size=500, overlap=100)

    assert len(chunks) > 1
    assert all(len(c) <= 500 for c in chunks)
    # Overlap: the start of each chunk repeats words from the end of the previous one.
    for previous, current in zip(chunks, chunks[1:]):
        assert current.split()[0] in previous.split()
    # No words are lost.
    assert set(" ".join(chunks).split()) == set(text.split())
