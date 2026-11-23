"""Background jobs. The API only ENQUEUES work here; the worker process (worker.py) RUNS it."""

import logging
import os
from datetime import datetime

from redis import Redis
from rq import Queue
from sqlalchemy import select

from app.agent import run_agent
from app.db import SessionLocal  # also loads .env
from app.models import Lead, LeadResult, Meeting, Message, ScheduledAction
from app.outreach import classify_intent
from app.scoring import score_lead
from app.tools import IST

log = logging.getLogger(__name__)

QUEUE_NAME = "leads"
# The agent makes several LLM calls and may wait out rate limits, so allow more time.
JOB_TIMEOUT_SECONDS = 300

redis_conn = Redis.from_url(os.environ["REDIS_URL"])
queue = Queue(QUEUE_NAME, connection=redis_conn)


def enqueue_lead(lead_id: int) -> str:
    """Put a job on the Redis queue. Only the function name + lead_id are stored in Redis,
    not the lead itself: the worker reads fresh data from Postgres."""
    job = queue.enqueue(process_lead, lead_id, job_timeout=JOB_TIMEOUT_SECONDS)
    return job.id


def enqueue_reply(lead_id: int, message_id: int) -> str:
    job = queue.enqueue(process_reply, lead_id, message_id, job_timeout=JOB_TIMEOUT_SECONDS)
    return job.id


def process_lead(lead_id: int) -> None:
    """A brand-new lead: first contact."""
    _run_agent_job(lead_id, trigger="new_lead")


def process_reply(lead_id: int, message_id: int) -> None:
    """The lead answered one of our emails."""
    _run_agent_job(lead_id, trigger="reply", message_id=message_id)


def next_stage(outcome: str | None, trigger: str, has_meeting: bool) -> str:
    """Where the lead sits in the sales funnel after the agent acted."""
    if outcome == "disqualified":
        return "disqualified"
    if has_meeting:
        return "meeting_booked"
    if outcome == "escalated":
        return "escalated"
    return "engaged" if trigger == "reply" else "contacted"  # engaged = they wrote back


def _run_agent_job(lead_id: int, trigger: str, message_id: int | None = None) -> None:
    """Score and classify (fixed, cheap steps), then let the agent decide and act."""
    # The worker is a separate process, so it opens its own DB session (not the API's).
    with SessionLocal() as db:
        lead = db.get(Lead, lead_id)
        if lead is None:
            log.warning("Lead %s not found, skipping", lead_id)
            return

        # Commit "processing" right away so the dashboard can show progress.
        lead.status = "processing"
        db.commit()

        try:
            # The lead's first message starts the thread.
            if trigger == "new_lead" and lead.message and not lead.messages:
                db.add(Message(lead_id=lead.id, direction="inbound", body=lead.message, status="received"))
                db.flush()
                db.refresh(lead, ["messages"])
            new_message = db.get(Message, message_id) if message_id else None
            text_to_classify = new_message.body if new_message else lead.message

            if trigger == "reply":
                # They answered: cancel the "no reply yet" nudge.
                for action in db.scalars(select(ScheduledAction).where(
                        ScheduledAction.lead_id == lead.id, ScheduledAction.status == "pending")):
                    action.status = "cancelled"

            score, label = score_lead(lead)                  # Phase 2: ML, ~10 ms
            intent = classify_intent(text_to_classify)       # Phase 4: one LLM call, structured
            run, ctx = run_agent(db, lead, score, label, intent,  # Phase 8-9: agent decides + acts
                                 trigger=trigger, new_message=new_message)

            # The email the agent wrote becomes part of the thread.
            # (Sending is simulated: nothing leaves this machine. Phase 11 adds human approval.)
            if run.draft_body:
                db.add(Message(lead_id=lead.id, direction="outbound", subject=run.draft_subject,
                               body=run.draft_body, status="sent", agent_run_id=run.id))

            has_meeting = db.scalar(select(Meeting.id).where(
                Meeting.lead_id == lead.id, Meeting.status == "booked",
                Meeting.starts_at > datetime.now(IST))) is not None
            lead.stage = next_stage(run.outcome, trigger, has_meeting)

            # Summary row for the leads table. Re-processing updates the existing row
            # (lead_results.lead_id is unique: one result per lead).
            result = lead.result or LeadResult(lead_id=lead.id)
            result.score, result.score_label = score, label
            result.intent, result.intent_confidence = intent["intent"], intent["confidence"]
            result.drafted_message = run.draft_body
            result.retrieved_chunk_ids = list(ctx.retrieved) or None
            # A saved draft has always passed the number check (draft_reply rejects otherwise).
            result.grounded = True if run.draft_body else None
            result.regenerated = (ctx.draft_rejections > 0) if run.draft_body else None
            result.llm_latency_ms = intent["latency_ms"] + run.llm_latency_ms
            db.add(result)
            lead.status = "done"
            lead.error = None
            db.commit()
        except Exception as error:
            # Undo the half-finished work, then record WHY it failed.
            db.rollback()
            lead.status = "failed"
            lead.error = f"{type(error).__name__}: {error}"[:1000]
            db.commit()
            log.exception("Lead %s failed", lead_id)
            raise  # re-raise so RQ also marks the job as failed (visible in its failed-job registry)
