"""SQLAlchemy table definitions. Each class = one table, each attribute = one column."""

from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

# all-MiniLM-L6-v2 turns any text into a list of 384 numbers.
EMBEDDING_DIM = 384


class Lead(Base):
    """A sales lead as it arrives through the API."""

    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320), index=True)
    company: Mapped[str | None] = mapped_column(String(200))
    # Same categories as the dataset's "Lead Source" (e.g. "Google", "Direct Traffic"),
    # because the ML model in Phase 2 only understands those values.
    source: Mapped[str | None] = mapped_column(String(100))
    message: Mapped[str | None] = mapped_column(Text)

    # Activity data = the numeric features the ML model uses.
    total_visits: Mapped[int] = mapped_column(Integer, default=0)
    time_on_site: Mapped[int] = mapped_column(Integer, default=0)  # total seconds on website
    pages_per_visit: Mapped[float] = mapped_column(Float, default=0.0)
    # A category like "Email Opened" (dataset's "Last Activity"), not a timestamp.
    last_activity: Mapped[str | None] = mapped_column(String(100))

    # server_default: Postgres fills in the current time itself when the row is inserted.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Tracks the background job: new -> processing -> done / failed.
    status: Mapped[str] = mapped_column(String(20), default="new", server_default="new")
    # If the background job fails, the error message is kept here for debugging.
    error: Mapped[str | None] = mapped_column(Text)

    # One lead has at most one result. uselist=False makes `lead.result` an object, not a list.
    result: Mapped["LeadResult | None"] = relationship(back_populates="lead", uselist=False)

    # The database itself rejects any status outside the allowed four.
    __table_args__ = (
        CheckConstraint(
            "status IN ('new', 'processing', 'done', 'failed')", name="ck_leads_status"
        ),
    )


class LeadResult(Base):
    """The AI output for a lead: ML score, LLM intent, and the drafted message."""

    __tablename__ = "lead_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Foreign key -> leads.id. unique=True enforces "one result per lead".
    # ondelete=CASCADE: deleting a lead also deletes its result.
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), unique=True
    )
    score: Mapped[float | None] = mapped_column(Float)            # 0-100
    score_label: Mapped[str | None] = mapped_column(String(10))   # hot / warm / cold
    intent: Mapped[str | None] = mapped_column(String(30))        # pricing, demo_request, ...
    intent_confidence: Mapped[float | None] = mapped_column(Float)  # 0-1
    drafted_message: Mapped[str | None] = mapped_column(Text)
    # Postgres array of doc_chunks.id values, so we can show which facts the message used.
    retrieved_chunk_ids: Mapped[list[int] | None] = mapped_column(ARRAY(Integer))
    # Hallucination check results (None when no message was drafted, e.g. spam).
    grounded: Mapped[bool | None] = mapped_column(Boolean)     # every number found in the chunks
    regenerated: Mapped[bool | None] = mapped_column(Boolean)  # first draft failed the check
    llm_latency_ms: Mapped[int | None] = mapped_column(Integer)  # total time of all LLM calls
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    lead: Mapped[Lead] = relationship(back_populates="result")


class DocChunk(Base):
    """A ~500-character piece of a product document plus its embedding (used for RAG)."""

    __tablename__ = "doc_chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    doc_name: Mapped[str] = mapped_column(String(200))
    chunk_text: Mapped[str] = mapped_column(Text)
    # pgvector column: 384 floats. In Phase 3 we compare these with the <=> (cosine distance) operator.
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
