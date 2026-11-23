"""FastAPI application: creates the database tables on startup and defines the routes."""

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import models  # noqa: F401  (importing registers the tables on Base.metadata)
from app import rag
from app.db import Base, engine, get_db
from app.schemas import ChunkResult, IngestResponse


def init_db() -> None:
    """Enable pgvector, then create any tables that don't exist yet."""
    # engine.begin() opens a transaction and commits automatically at the end of the block.
    with engine.begin() as conn:
        # Must run BEFORE create_all, otherwise Postgres doesn't know the `vector` column type.
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    # create_all only creates missing tables; it never alters or drops existing ones.
    Base.metadata.create_all(bind=engine)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Code before `yield` runs once when the server starts; code after it runs on shutdown."""
    init_db()
    yield


app = FastAPI(
    title="LeadFlow AI Sales Platform",
    description="Scores leads with ML, classifies intent with an LLM, drafts grounded outreach with RAG.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health(db: Session = Depends(get_db)):
    """Quick check that the API is up AND can reach the database."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}


@app.post("/admin/ingest", response_model=IngestResponse)
def ingest_docs(db: Session = Depends(get_db)):
    """Chunk + embed every file in backend/docs and (re)store them in doc_chunks."""
    return rag.ingest(db)


@app.get("/search", response_model=list[ChunkResult])
def search(
    q: str = Query(..., min_length=2, description="Question to search the product docs for"),
    k: int = Query(3, ge=1, le=10, description="How many chunks to return"),
    db: Session = Depends(get_db),
):
    """Return the k doc chunks closest in meaning to q (smallest cosine distance first)."""
    return rag.retrieve(db, q, k)
