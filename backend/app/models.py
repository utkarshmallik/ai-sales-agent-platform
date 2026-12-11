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
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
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
    # Where the lead is in the SALES funnel (different from `status`, which is about the job):
    # new -> contacted -> engaged -> meeting_booked, or escalated / disqualified.
    stage: Mapped[str] = mapped_column(String(30), default="new", server_default="new")
    # Phase 14: the REAL result, recorded by the sales team (True = became a customer).
    # None = not known yet. This is the best training label the platform can collect.
    converted: Mapped[bool | None] = mapped_column(Boolean)

    # One lead has at most one result. uselist=False makes `lead.result` an object, not a list.
    # cascade: the result belongs to the lead, so deleting the lead deletes its result
    # (without it, SQLAlchemy would try to set lead_results.lead_id = NULL and fail).
    result: Mapped["LeadResult | None"] = relationship(
        back_populates="lead", uselist=False, cascade="all, delete-orphan"
    )
    # The email thread, oldest first.
    messages: Mapped[list["Message"]] = relationship(
        back_populates="lead", order_by="Message.id", cascade="all, delete-orphan"
    )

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


# ======================================================================= agent (Phase 8)

class AgentRun(Base):
    """One time the agent worked on a lead: why it started, what it decided, what it cost."""

    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    trigger: Mapped[str] = mapped_column(String(20))            # new_lead / reply / followup
    status: Mapped[str] = mapped_column(String(20), default="running")  # running / done / failed
    # What the agent finally did: reply_drafted / escalated / disqualified.
    outcome: Mapped[str | None] = mapped_column(String(30))
    summary: Mapped[str | None] = mapped_column(Text)            # agent's own one-line explanation
    draft_subject: Mapped[str | None] = mapped_column(String(300))
    draft_body: Mapped[str | None] = mapped_column(Text)
    steps_count: Mapped[int] = mapped_column(Integer, default=0)       # tool calls made
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)      # cost tracking
    llm_latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    # Phase 14: reviewer lessons that were in the prompt for this run (so the trace explains them).
    lessons_used: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    # Phase 15: prompt-injection signals the scanner found in the lead's text (None = none).
    injection_signals: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # order_by keeps steps in the order they happened.
    steps: Mapped[list["AgentStep"]] = relationship(
        back_populates="run", order_by="AgentStep.step_no", cascade="all, delete-orphan"
    )


class AgentStep(Base):
    """One tool call inside a run: the trace that explains WHY the agent did what it did."""

    __tablename__ = "agent_steps"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    step_no: Mapped[int] = mapped_column(Integer)
    tool_name: Mapped[str] = mapped_column(String(50))
    # JSONB = JSON stored in a binary, queryable format. Arguments/results vary per tool.
    arguments: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict] = mapped_column(JSONB)
    ok: Mapped[bool] = mapped_column(Boolean)                 # False = tool rejected the call
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    run: Mapped[AgentRun] = relationship(back_populates="steps")


class Meeting(Base):
    """Calendar of sales demos. The agent reads it to offer only free slots."""

    __tablename__ = "meetings"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), unique=True)  # no double booking
    duration_min: Mapped[int] = mapped_column(Integer, default=30)
    status: Mapped[str] = mapped_column(String(20), default="booked")  # booked / cancelled
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ScheduledAction(Base):
    """Something the agent wants to happen later, e.g. "follow up in 3 days if no reply".
    Phase 10's scheduler picks up due rows and wakes the agent."""

    __tablename__ = "scheduled_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(20), default="followup")
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    note: Mapped[str | None] = mapped_column(Text)
    # pending -> queued (scheduler claimed it) -> done / skipped, or cancelled before it was due
    status: Mapped[str] = mapped_column(String(20), default="pending")
    skip_reason: Mapped[str | None] = mapped_column(Text)  # why a due follow-up was not sent
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ======================================================================= conversations (Phase 9)

class Message(Base):
    """One email in a lead's thread. inbound = from the lead, outbound = from us (the agent)."""

    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    direction: Mapped[str] = mapped_column(String(10))   # inbound / outbound
    subject: Mapped[str | None] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    # inbound: received.
    # outbound: pending_approval -> sent / rejected, or superseded by a newer draft.
    # (Sending is simulated in mailer.py: nothing leaves this machine.)
    status: Mapped[str] = mapped_column(String(20))
    agent_run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Phase 11: human review
    risk_reasons: Mapped[list[str] | None] = mapped_column(ARRAY(Text))  # why it needed approval
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    edited: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # human changed it
    # Phase 14: the agent's text before the human edit. Without it an edit destroys the evidence
    # of what the agent got wrong, and there is nothing to learn from.
    original_body: Mapped[str | None] = mapped_column(Text)

    lead: Mapped[Lead] = relationship(back_populates="messages")

    __table_args__ = (
        CheckConstraint("direction IN ('inbound', 'outbound')", name="ck_messages_direction"),
    )
