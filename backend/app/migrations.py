"""Small hand-written database migrations, run at startup after create_all.

create_all only creates MISSING TABLES; it never adds a column to a table that already exists.
A real team would use Alembic (versioned migration scripts). We have only a couple of changes,
so each one is written to be safe to run on every startup ("idempotent").
"""

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import AgentRun, Lead, Message

COLUMN_MIGRATIONS = [
    # Phase 9: sales funnel stage on each lead.
    "ALTER TABLE leads ADD COLUMN IF NOT EXISTS stage VARCHAR(30) NOT NULL DEFAULT 'new'",
    # Phase 10: why the scheduler skipped a due follow-up.
    "ALTER TABLE scheduled_actions ADD COLUMN IF NOT EXISTS skip_reason TEXT",
    # Phase 11: human approval of outbound emails.
    "ALTER TABLE messages ADD COLUMN IF NOT EXISTS risk_reasons TEXT[]",
    "ALTER TABLE messages ADD COLUMN IF NOT EXISTS sent_at TIMESTAMPTZ",
    "ALTER TABLE messages ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ",
    "ALTER TABLE messages ADD COLUMN IF NOT EXISTS review_note TEXT",
    "ALTER TABLE messages ADD COLUMN IF NOT EXISTS edited BOOLEAN NOT NULL DEFAULT false",
    # Emails sent before Phase 11 have no sent_at: use their creation time.
    "UPDATE messages SET sent_at = created_at WHERE direction = 'outbound' AND status = 'sent' AND sent_at IS NULL",
    # Phase 14: learning loop.
    "ALTER TABLE leads ADD COLUMN IF NOT EXISTS converted BOOLEAN",
    "ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS lessons_used TEXT[]",
    "ALTER TABLE messages ADD COLUMN IF NOT EXISTS original_body TEXT",
    # Phase 15: prompt-injection defences.
    "ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS injection_signals TEXT[]",
]

OUTCOME_TO_STAGE = {"reply_drafted": "contacted", "escalated": "escalated", "disqualified": "disqualified"}


def run_column_migrations(conn) -> None:
    for statement in COLUMN_MIGRATIONS:
        conn.execute(text(statement))  # IF NOT EXISTS makes re-running harmless


def backfill_conversations(db: Session) -> int:
    """Leads created before Phase 9 have no messages. Rebuild their thread from what we know:
    the lead's original message (inbound) and the last draft we produced (outbound).
    Only touches leads with NO messages, so running it again changes nothing."""
    leads = db.scalars(select(Lead).where(~Lead.messages.any())).all()
    for lead in leads:
        if lead.message:
            db.add(Message(lead_id=lead.id, direction="inbound", body=lead.message,
                           status="received", created_at=lead.created_at))

        last_run = db.scalar(select(AgentRun)
                             .where(AgentRun.lead_id == lead.id, AgentRun.status == "done")
                             .order_by(AgentRun.id.desc()).limit(1))
        if last_run and last_run.draft_body:
            db.add(Message(lead_id=lead.id, direction="outbound", subject=last_run.draft_subject,
                           body=last_run.draft_body, status="sent", agent_run_id=last_run.id,
                           created_at=last_run.finished_at or last_run.created_at))
        elif lead.result and lead.result.drafted_message:  # Phase 4-7 pipeline draft
            db.add(Message(lead_id=lead.id, direction="outbound", subject="Re: your enquiry",
                           body=lead.result.drafted_message, status="sent",
                           created_at=lead.result.created_at))

        if lead.stage == "new":
            if last_run and last_run.outcome:
                lead.stage = OUTCOME_TO_STAGE.get(last_run.outcome, "new")
            elif lead.result and lead.result.drafted_message:
                lead.stage = "contacted"
            elif lead.result and lead.result.intent in ("spam", "not_interested"):
                lead.stage = "disqualified"
    db.commit()
    return len(leads)
