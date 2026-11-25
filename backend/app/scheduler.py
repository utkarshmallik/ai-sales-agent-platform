"""The follow-up scheduler: wakes the agent when a planned follow-up is due.

Every POLL_SECONDS it finds due rows in scheduled_actions, CLAIMS them (pending -> queued)
and puts a process_followup job on the same Redis queue the worker already reads.

Run from the backend folder:
    python -m app.scheduler          # loop forever
    python -m app.scheduler --once   # one round (handy for demos and testing)
"""

import argparse
import logging
import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import tasks
from app.db import SessionLocal
from app.models import Lead, ScheduledAction

log = logging.getLogger(__name__)

POLL_SECONDS = 30
BATCH_SIZE = 20  # claim at most this many per round so one round stays quick


def claim_due_actions(db: Session, only_lead_ids: list[int] | None = None) -> list[tuple[int, int]]:
    """Mark due follow-ups as 'queued' and return their (action_id, lead_id).
    only_lead_ids limits the round to certain leads (used by tests so they never touch real data).

    FOR UPDATE SKIP LOCKED: each row we select is locked until we commit, and a second
    scheduler running at the same time SKIPS locked rows instead of waiting for them.
    So two schedulers can never queue the same follow-up twice."""
    stmt = (select(ScheduledAction)
            .where(ScheduledAction.status == "pending", ScheduledAction.due_at <= func.now())
            .order_by(ScheduledAction.due_at)
            .limit(BATCH_SIZE)
            .with_for_update(skip_locked=True))
    if only_lead_ids is not None:
        stmt = stmt.where(ScheduledAction.lead_id.in_(only_lead_ids))
    due = db.scalars(stmt).all()

    claimed = []
    for action in due:
        lead = db.get(Lead, action.lead_id)
        if lead is None:
            action.status = "cancelled"
            continue
        if lead.status in ("new", "processing"):
            continue  # the agent is busy with this lead (e.g. a reply just came in); next round
        action.status = "queued"
        lead.status = "new"  # blocks a parallel reply job, like POST /leads/{id}/messages does
        claimed.append((action.id, lead.id))
    db.commit()  # releases the locks
    return claimed


def run_once(only_lead_ids: list[int] | None = None) -> int:
    """One scheduling round. Returns how many follow-ups were queued."""
    with SessionLocal() as db:
        claimed = claim_due_actions(db, only_lead_ids)
        for action_id, lead_id in claimed:
            try:
                tasks.enqueue_followup(lead_id, action_id)
                log.info("Queued follow-up %s for lead %s", action_id, lead_id)
            except Exception:
                # Redis down: put the row back so the next round tries again.
                action, lead = db.get(ScheduledAction, action_id), db.get(Lead, lead_id)
                action.status, lead.status = "pending", "done"
                db.commit()
                log.exception("Could not queue follow-up %s; will retry", action_id)
                claimed = [c for c in claimed if c[0] != action_id]
        return len(claimed)


def main() -> None:
    parser = argparse.ArgumentParser(description="LeadFlow follow-up scheduler")
    parser.add_argument("--once", action="store_true", help="run one round and exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.once:
        print(f"Queued {run_once()} follow-up(s).")
        return
    log.info("Scheduler started: checking for due follow-ups every %s s", POLL_SECONDS)
    while True:
        try:
            run_once()
        except Exception:
            log.exception("Scheduler round failed; retrying next round")  # e.g. DB restarting
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
