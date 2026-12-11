"""Background jobs. The API only ENQUEUES work here; the worker process (worker.py) RUNS it."""

import logging
import os
from datetime import datetime

from redis import Redis
from rq import Queue
from sqlalchemy import func, select

from app.agent import run_agent
from app.db import SessionLocal  # also loads .env
from app.models import Lead, LeadResult, Meeting, Message, ScheduledAction
from app.outreach import classify_intent
from app.scoring import score_lead
from app import guardrails, mailer
from app.tools import IST, MAX_FOLLOWUPS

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


def enqueue_followup(lead_id: int, action_id: int) -> str:
    job = queue.enqueue(process_followup, lead_id, action_id, job_timeout=JOB_TIMEOUT_SECONDS)
    return job.id


def process_lead(lead_id: int) -> None:
    """A brand-new lead: first contact."""
    _run_agent_job(lead_id, trigger="new_lead")


def process_reply(lead_id: int, message_id: int) -> None:
    """The lead answered one of our emails."""
    _run_agent_job(lead_id, trigger="reply", message_id=message_id)


def process_followup(lead_id: int, action_id: int) -> None:
    """A planned follow-up is due (queued by scheduler.py)."""
    _run_agent_job(lead_id, trigger="followup", action_id=action_id)


def followups_sent(db, lead_id: int) -> int:
    return db.scalar(select(func.count()).select_from(ScheduledAction).where(
        ScheduledAction.lead_id == lead_id, ScheduledAction.kind == "followup",
        ScheduledAction.status == "done"))


def followup_skip_reason(db, lead: Lead, action: ScheduledAction) -> str | None:
    """Plain rules, checked BEFORE spending any LLM tokens. None = go ahead."""
    if action.status != "queued":
        return f"action is {action.status}"  # cancelled after the scheduler claimed it
    if lead.stage in ("disqualified", "meeting_booked", "escalated"):
        return f"lead stage is {lead.stage}"
    if lead.converted is not None:
        return "deal closed: the sales team recorded the outcome"  # won or lost, no more nudges
    if lead.last_activity == "Unsubscribed":
        return "lead unsubscribed"
    replied = db.scalar(select(Message.id).where(
        Message.lead_id == lead.id, Message.direction == "inbound",
        Message.created_at > action.created_at).limit(1))
    if replied:
        return "lead replied after this follow-up was planned"
    if followups_sent(db, lead.id) >= MAX_FOLLOWUPS:
        return f"already sent {MAX_FOLLOWUPS} follow-ups"
    awaiting = db.scalar(select(Message.id).where(
        Message.lead_id == lead.id, Message.status == "pending_approval").limit(1))
    if awaiting:
        return "an earlier email is still awaiting human approval"  # don't nudge about an unsent email
    return None


def deliver_draft(db, lead: Lead, run, score_label: str, was_corrected: bool) -> Message:
    """Turn the agent's draft into an outbound message: sent now, or held for a human.
    An older draft still waiting for approval is superseded: the lead must only ever get
    the latest, most informed email."""
    _supersede_pending_drafts(db, lead, f"replaced by a newer draft (run {run.id})")
    reasons = guardrails.needs_approval(score_label, run.draft_body, was_corrected,
                                        injection_signals=run.injection_signals)
    message = Message(lead_id=lead.id, direction="outbound", subject=run.draft_subject,
                      body=run.draft_body, agent_run_id=run.id,
                      status="pending_approval" if reasons else "sent", risk_reasons=reasons or None)
    if not reasons:
        mailer.send(message, lead.email)  # low risk: the agent sends on its own
    db.add(message)
    return message


def _supersede_pending_drafts(db, lead: Lead, why: str) -> None:
    for old in db.scalars(select(Message).where(
            Message.lead_id == lead.id, Message.status == "pending_approval")):
        old.status, old.review_note = "superseded", why


def next_stage(outcome: str | None, trigger: str, has_meeting: bool, current: str = "new") -> str:
    """Where the lead sits in the sales funnel after the agent acted."""
    if outcome == "disqualified":
        return "disqualified"
    if has_meeting:
        return "meeting_booked"
    if outcome == "escalated":
        return "escalated"
    if trigger == "followup":
        return current if current != "new" else "contacted"  # a nudge doesn't change the stage
    return "engaged" if trigger == "reply" else "contacted"  # engaged = they wrote back


def _run_agent_job(lead_id: int, trigger: str, message_id: int | None = None,
                   action_id: int | None = None) -> None:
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

            followup = db.get(ScheduledAction, action_id) if action_id else None
            if followup is not None:
                reason = followup_skip_reason(db, lead, followup)
                if reason:  # nothing to do: no LLM call, no tokens spent
                    followup.status, followup.skip_reason = "skipped", reason
                    lead.status = "done"
                    db.commit()
                    log.info("Skipped follow-up %s for lead %s: %s", action_id, lead_id, reason)
                    return
                # Classify the last thing the lead said (the reply, or the first message).
                last_inbound = next((m for m in reversed(lead.messages) if m.direction == "inbound"), None)
                text_to_classify = last_inbound.body if last_inbound else lead.message

            if trigger == "reply":
                # They answered: cancel the "no reply yet" nudge.
                for action in db.scalars(select(ScheduledAction).where(
                        ScheduledAction.lead_id == lead.id, ScheduledAction.status == "pending")):
                    action.status = "cancelled"
                # A draft still waiting for approval answers an OLD state of the conversation.
                _supersede_pending_drafts(db, lead, "the lead replied before it was approved")

            score, label = score_lead(lead)                  # Phase 2: ML, ~10 ms
            intent = classify_intent(text_to_classify)       # Phase 4: one LLM call, structured
            run, ctx = run_agent(db, lead, score, label, intent,  # Phase 8-10: agent decides + acts
                                 trigger=trigger, new_message=new_message, followup=followup,
                                 followups_done=followups_sent(db, lead.id))
            if followup is not None:
                followup.status = "done"

            # The email the agent wrote: send it now, or park it in the approval inbox.
            if run.draft_body:
                deliver_draft(db, lead, run, score_label=label, was_corrected=ctx.draft_rejections > 0)
            elif run.outcome == "disqualified":
                _supersede_pending_drafts(db, lead, "lead was disqualified")

            has_meeting = db.scalar(select(Meeting.id).where(
                Meeting.lead_id == lead.id, Meeting.status == "booked",
                Meeting.starts_at > datetime.now(IST))) is not None
            lead.stage = next_stage(run.outcome, trigger, has_meeting, current=lead.stage)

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
            if action_id:  # don't leave the follow-up stuck in "queued"
                action = db.get(ScheduledAction, action_id)
                action.status, action.skip_reason = "failed", lead.error
            db.commit()
            log.exception("Lead %s failed", lead_id)
            raise  # re-raise so RQ also marks the job as failed (visible in its failed-job registry)
