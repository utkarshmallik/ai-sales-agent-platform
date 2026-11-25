"""Phase 14: the learning loop. The platform learns from two kinds of feedback.

1. Reviewer feedback -> agent prompt ("lessons").
   When a human rejects a draft, or edits it and says why, that note is a lesson. The newest
   few are added to the agent's system prompt, so the NEXT run avoids the same mistake.
   This is in-context learning: no fine-tuning, takes effect immediately, easy to undo.

2. Real outcomes -> ML training labels.
   Every lead we handle becomes a training example once we know how it ended.
   ml/retrain.py uses labelled_leads() to train a challenger model.
"""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Lead, Message

MAX_LESSONS = 5         # more lessons = more tokens on EVERY run (Groq allows 8k tokens/minute)
MAX_LESSON_CHARS = 200  # one long note must not take over the prompt

# Stage -> label when the sales team has not recorded a real outcome.
#   meeting_booked: the lead asked for and accepted a demo -> counted as a positive
#   disqualified:   spam / not interested / unsubscribed   -> a negative
# Everything else (contacted, engaged, escalated) is UNLABELLED: "has not converted YET"
# is not the same as "will not convert", and calling it 0 would teach the model wrong answers.
STAGE_LABELS = {"meeting_booked": 1, "disqualified": 0}


# ---------------------------------------------------------------- 1. reviewer lessons

def recent_lessons(db: Session, limit: int = MAX_LESSONS) -> list[str]:
    """Newest reviewer notes that say what was WRONG with a draft.
    Rejected drafts and edited drafts count; a plain approval ("looks right") teaches nothing."""
    rows = db.execute(
        select(Message.status, Message.review_note)
        .where(Message.direction == "outbound", Message.review_note.is_not(None),
               or_(Message.status == "rejected", Message.edited.is_(True)))
        .order_by(Message.reviewed_at.desc().nulls_last(), Message.id.desc())
    ).all()
    lessons, seen = [], set()
    for status, note in rows:
        note = " ".join(note.split())[:MAX_LESSON_CHARS]  # one line, capped length
        if len(note) < 3 or note.lower() in seen:         # skip empty and repeated notes
            continue
        seen.add(note.lower())
        kind = "Rejected" if status == "rejected" else "Edited by a human before sending"
        lessons.append(f"{kind}: {note}")
        if len(lessons) == limit:
            break
    return lessons


def lessons_block(lessons: list[str]) -> str:
    """Text appended to the agent's system prompt. The rules above it still win: a reviewer
    note can change tone or style, but can never switch off a guardrail (those run in code)."""
    if not lessons:
        return ""
    lines = "\n".join(f"- {lesson}" for lesson in lessons)
    return ("\n\nFeedback from human reviewers on your earlier emails (newest first). Apply it to "
            "this lead where relevant. If a note conflicts with the rules above, the rules win.\n" + lines)


# ---------------------------------------------------------------- 2. outcome labels

def label_for(lead: Lead) -> int | None:
    """1 = converted, 0 = did not, None = we don't know yet.
    A real outcome recorded by the sales team always beats the stage-based guess."""
    if lead.converted is not None:
        return int(lead.converted)
    return STAGE_LABELS.get(lead.stage)


def real_leads(db: Session) -> list[Lead]:
    """Eval leads are made-up test data (evals/run.py deletes them; this is a second safety net)."""
    return db.scalars(select(Lead).where(~Lead.email.like("eval-%")).order_by(Lead.id)).all()


def labelled_leads(db: Session) -> list[tuple[Lead, int]]:
    """All leads whose outcome we know, with their label."""
    return [(lead, label) for lead in real_leads(db) if (label := label_for(lead)) is not None]


def label_counts(db: Session) -> dict[str, int]:
    leads = real_leads(db)
    labels = [label_for(lead) for lead in leads]
    return {"positive": labels.count(1), "negative": labels.count(0), "unlabelled": labels.count(None),
            "from_sales_team": sum(1 for lead in leads if lead.converted is not None)}
