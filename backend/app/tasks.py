"""Background jobs. The API only ENQUEUES work here; the worker process (worker.py) RUNS it."""

import logging
import os

from redis import Redis
from rq import Queue

from app.db import SessionLocal  # also loads .env
from app.models import Lead, LeadResult
from app.outreach import classify_intent, draft_outreach
from app.scoring import score_lead

log = logging.getLogger(__name__)

QUEUE_NAME = "leads"
JOB_TIMEOUT_SECONDS = 120  # a job running longer than this is killed and marked failed

redis_conn = Redis.from_url(os.environ["REDIS_URL"])
queue = Queue(QUEUE_NAME, connection=redis_conn)


def enqueue_lead(lead_id: int) -> str:
    """Put a job on the Redis queue. Only the function name + lead_id are stored in Redis,
    not the lead itself: the worker reads fresh data from Postgres."""
    job = queue.enqueue(process_lead, lead_id, job_timeout=JOB_TIMEOUT_SECONDS)
    return job.id


def process_lead(lead_id: int) -> None:
    """Run the full AI pipeline for one lead: score -> intent -> draft -> save."""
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
            intent = classify_intent(lead.message)           # Phase 4: LLM call
            draft = draft_outreach(lead, intent["intent"], db)  # Phase 3+4: RAG + LLM

            db.add(LeadResult(
                lead_id=lead.id,
                score=score,
                score_label=label,
                intent=intent["intent"],
                intent_confidence=intent["confidence"],
                drafted_message=draft["message"] if draft else None,
                retrieved_chunk_ids=draft["chunk_ids"] if draft else None,
                grounded=draft["grounded"] if draft else None,
                regenerated=draft["regenerated"] if draft else None,
                llm_latency_ms=intent["latency_ms"] + (draft["latency_ms"] if draft else 0),
            ))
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
