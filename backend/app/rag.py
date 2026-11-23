"""RAG building blocks: chunk the product docs, embed them, store them in pgvector, retrieve the closest ones."""

from functools import lru_cache
from pathlib import Path

from sentence_transformers import SentenceTransformer
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import DocChunk

DOCS_DIR = Path(__file__).resolve().parents[1] / "docs"
MODEL_NAME = "all-MiniLM-L6-v2"  # small (~90 MB), free, runs on CPU, outputs 384 numbers
CHUNK_SIZE = 500                 # characters per chunk
CHUNK_OVERLAP = 100              # characters shared by neighbouring chunks


@lru_cache(maxsize=1)
def get_embedder() -> SentenceTransformer:
    """Load the embedding model once (first call downloads it, later calls reuse it)."""
    return SentenceTransformer(MODEL_NAME)


def embed(texts: list[str]) -> list[list[float]]:
    # normalize_embeddings=True scales every vector to length 1, so cosine distance
    # depends only on direction (meaning), not on text length.
    return get_embedder().encode(texts, normalize_embeddings=True).tolist()


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Split text into ~`size`-character pieces; each piece repeats the last ~`overlap`
    characters of the previous one, so a fact cut at a boundary still appears whole somewhere."""
    text = " ".join(text.split())  # collapse newlines/extra spaces into single spaces
    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            # Step back to the last space so we never cut a word (or "$49") in half.
            space = text.rfind(" ", start, end)
            if space > start:
                end = space
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        # Next chunk starts `overlap` characters before this one ended...
        start = end - overlap
        # ...moved forward to the start of a whole word.
        if text[start - 1] != " ":
            next_space = text.find(" ", start, end)
            if next_space != -1:
                start = next_space + 1
    return chunks


def ingest(db: Session) -> dict:
    """Re-build the doc_chunks table from every markdown file in docs/."""
    # Delete old chunks first, so running ingest twice doesn't create duplicates.
    db.execute(delete(DocChunk))

    files = sorted(DOCS_DIR.glob("*.md"))
    rows = []  # (doc_name, chunk_text)
    for path in files:
        for chunk in chunk_text(path.read_text(encoding="utf-8")):
            rows.append((path.name, chunk))

    # Embed all chunks in ONE batch call: much faster than one call per chunk.
    vectors = embed([text for _, text in rows])
    db.add_all(
        DocChunk(doc_name=name, chunk_text=text, embedding=vector)
        for (name, text), vector in zip(rows, vectors)
    )
    db.commit()
    return {"docs": len(files), "chunks": len(rows)}


def retrieve(db: Session, query: str, k: int = 3) -> list[dict]:
    """Return the k chunks closest in meaning to `query`, nearest first."""
    query_vector = embed([query])[0]
    # cosine_distance() is pgvector's `<=>` operator. The generated SQL is:
    #   SELECT ..., embedding <=> :query AS distance FROM doc_chunks ORDER BY distance LIMIT k
    # Distance = 1 - cosine similarity: 0 = same meaning, 1 = unrelated, 2 = opposite.
    distance = DocChunk.embedding.cosine_distance(query_vector).label("distance")
    rows = db.execute(
        select(DocChunk.id, DocChunk.doc_name, DocChunk.chunk_text, distance)
        .order_by(distance)
        .limit(k)
    ).all()
    return [
        {"id": r.id, "doc_name": r.doc_name, "chunk_text": r.chunk_text,
         "distance": round(float(r.distance), 4)}
        for r in rows
    ]
