"""Background jobs. The API only ENQUEUES work here; the worker process (worker.py) RUNS it."""

import logging
import os

from redis import Redis
from rq import Queue

from app.agent import run_agent
from app.db import SessionLocal  # also loads .env
from app.models import Lead, LeadResult
from app.outreach import classify_intent
from app.scoring import score_lead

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


def process_lead(lead_id: int) -> None:
    """Score and classify the lead (fixed, cheap steps), then let the agent decide and act."""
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
            score, label = score_lead(lead)                  # Phase 2: ML, ~10 ms
            intent = classify_intent(lead.message)           # Phase 4: one LLM call, structured
            run, ctx = run_agent(db, lead, score, label, intent)  # Phase 8: agent decides + acts

            # Summary row for the leads table. Re-processing a lead updates its existing row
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
