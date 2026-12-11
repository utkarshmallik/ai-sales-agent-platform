"""Pydantic models: the exact shape of data going into and out of the API.
FastAPI uses them to validate input, convert output to JSON, and draw the /docs page."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# The only labels the LLM is allowed to return.
Intent = Literal["pricing", "demo_request", "support", "later", "not_interested", "spam"]

# Same values as the training data, so the ML model recognises them (see ml/train_model.py).
LeadSource = Literal[
    "Google", "Direct Traffic", "Olark Chat", "Organic Search", "Reference",
    "Welingak Website", "Referral Sites", "Facebook", "bing", "Click2call",
    "Live Chat", "Social Media",
]
LastActivity = Literal[
    "Email Opened", "SMS Sent", "Olark Chat Conversation", "Page Visited on Website",
    "Converted to Lead", "Email Bounced", "Email Link Clicked", "Form Submitted on Website",
    "Unreachable", "Unsubscribed", "Had a Phone Conversation",
]


# ---------------------------------------------------------------- leads: input

class LeadCreate(BaseModel):
    """Body of POST /leads. FastAPI rejects anything that doesn't match with a 422 error."""
    name: str = Field(min_length=1, max_length=200)
    # Simple pattern check (something@something.something) without an extra library.
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=320)
    company: str | None = Field(default=None, max_length=200)
    source: LeadSource | None = None
    message: str | None = Field(default=None, max_length=2000)
    total_visits: int = Field(default=0, ge=0)
    time_on_site: int = Field(default=0, ge=0, description="Total seconds spent on the website")
    pages_per_visit: float = Field(default=0, ge=0)
    last_activity: LastActivity | None = None


# ---------------------------------------------------------------- leads: output

class LeadQueued(BaseModel):
    """Returned immediately by POST /leads (202 Accepted)."""
    id: int
    status: str


class LeadResultOut(BaseModel):
    # from_attributes=True lets Pydantic read SQLAlchemy objects (obj.score) not just dicts.
    model_config = ConfigDict(from_attributes=True)
    score: float | None
    score_label: str | None
    intent: str | None
    intent_confidence: float | None
    drafted_message: str | None
    retrieved_chunk_ids: list[int] | None
    grounded: bool | None
    regenerated: bool | None
    llm_latency_ms: int | None
    created_at: datetime


class LeadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    email: str
    company: str | None
    source: str | None
    message: str | None
    total_visits: int
    time_on_site: int
    pages_per_visit: float
    last_activity: str | None
    status: str
    stage: str
    converted: bool | None = None  # real outcome from the sales team (None = not known yet)
    error: str | None
    created_at: datetime
    result: LeadResultOut | None  # None until the background job has finished


class Stats(BaseModel):
    total_leads: int
    by_status: dict[str, int]
    by_label: dict[str, int]
    by_intent: dict[str, int]
    avg_llm_latency_ms: float | None
    grounded_rate: float | None  # share of drafted messages that passed the number check
    agent_outcomes: dict[str, int]      # reply_drafted / escalated / disqualified
    avg_agent_steps: float | None       # tool calls per run
    avg_agent_tokens: float | None      # cost per run
    by_stage: dict[str, int]            # sales funnel
    meetings_booked: int                # upcoming demos
    followups_pending: int              # planned, not yet due
    followups_sent: int                 # nudges actually sent
    followups_skipped: int              # due, but rules said no (e.g. the lead replied)
    autonomy_mode: str                  # review_all / risk_based / full_auto
    approvals_pending: int
    emails_by_status: dict[str, int]    # outbound: sent / rejected / superseded / pending_approval
    emails_edited: int                  # approved after a human changed them


class ScheduledActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    lead_id: int
    lead_name: str | None = None
    kind: str
    due_at: datetime
    note: str | None
    status: str
    skip_reason: str | None
    created_at: datetime


# ---------------------------------------------------------------- conversations

class MessageIn(BaseModel):
    """An email reply from the lead (what an email provider's webhook would send us)."""
    subject: str | None = Field(default=None, max_length=300)
    body: str = Field(min_length=1, max_length=5000)


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    lead_id: int
    direction: str           # inbound (from lead) / outbound (from us)
    subject: str | None
    body: str
    status: str              # received / pending_approval / sent / rejected / superseded
    agent_run_id: int | None
    created_at: datetime
    risk_reasons: list[str] | None = None
    sent_at: datetime | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = None
    edited: bool = False
    original_body: str | None = None  # the agent's text, if a human edited it


class ApprovalItem(MessageOut):
    """A draft in the approval inbox, with enough lead context to decide quickly."""
    lead_name: str
    lead_email: str
    score_label: str | None
    intent: str | None


class ApproveIn(BaseModel):
    """Optionally edit the draft before it goes out."""
    subject: str | None = Field(default=None, max_length=300)
    body: str | None = Field(default=None, min_length=1, max_length=5000)
    note: str | None = Field(default=None, max_length=1000)


class RejectIn(BaseModel):
    note: str = Field(min_length=3, max_length=1000, description="Why it must not be sent")


class OutcomeIn(BaseModel):
    """The sales team records how a lead really ended (the best training label we can get)."""
    converted: bool
    note: str | None = Field(default=None, max_length=500)


class LearningStatus(BaseModel):
    """GET /learning: what the platform has learned and from what."""
    lessons_in_use: list[str]        # reviewer notes the agent currently sees
    labels: dict[str, int]           # positive / negative / unlabelled / from_sales_team
    min_labels_to_retrain: int
    model_file_updated: datetime     # when model.joblib last changed
    last_retrain: dict | None        # newest entry of ml/retrain_history.json
    retrain_attempts: int


class MeetingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    lead_id: int | None
    lead_name: str | None = None
    starts_at: datetime
    duration_min: int
    status: str


# ---------------------------------------------------------------- agent trace

class AgentStepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    step_no: int
    tool_name: str
    arguments: dict
    result: dict
    ok: bool
    created_at: datetime


class AgentRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    lead_id: int
    trigger: str
    status: str
    outcome: str | None
    summary: str | None
    draft_subject: str | None
    draft_body: str | None
    steps_count: int
    llm_calls: int
    total_tokens: int
    llm_latency_ms: int
    error: str | None
    lessons_used: list[str] | None = None  # reviewer feedback that was in the prompt
    injection_signals: list[str] | None = None  # Phase 15: what the injection scanner flagged
    created_at: datetime
    finished_at: datetime | None
    steps: list[AgentStepOut]


class IngestResponse(BaseModel):
    docs: int    # how many markdown files were read
    chunks: int  # how many chunks were stored


class ChunkOut(BaseModel):
    """A stored doc chunk (used by the dashboard to show which facts a draft used)."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    doc_name: str
    chunk_text: str


class ChunkResult(BaseModel):
    id: int
    doc_name: str
    chunk_text: str
    distance: float  # cosine distance to the query: smaller = more relevant


class IntentResult(BaseModel):
    """Validates the LLM's intent JSON. Anything else (wrong label, confidence 1.7,
    missing field) raises a ValidationError, so bad LLM output never reaches the DB."""
    intent: Intent
    confidence: float = Field(ge=0, le=1)  # ge/le = greater-or-equal / less-or-equal
    reason: str
