"""Phase 10: scheduler, follow-up skip rules, limits, business hours. Fake LLM, real Postgres."""

import json
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app import agent, scheduler, tasks
from app.db import SessionLocal
from app.llm import LLMReply
from app.models import AgentRun, Lead, Message, ScheduledAction
from app.tools import (
    IST, MAX_FOLLOWUPS, AgentContext, DraftReplyArgs, ScheduleFollowupArgs, ToolError,
    draft_reply, next_business_time, schedule_followup,
)

PAST = datetime.now(IST) - timedelta(days=3)


def call(name, **arguments):
    return {"id": f"call_{uuid.uuid4().hex[:6]}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)}}


def make_lead(db, **overrides) -> Lead:
    """A contacted lead with a 2-message thread, created 3 days ago."""
    fields = dict(name="Neha Test", email=f"fu-{uuid.uuid4().hex[:8]}@example.com", company="Test Co",
                  source="Google", last_activity="Email Opened", total_visits=3, time_on_site=600,
                  pages_per_visit=2.0, message="What does Pro cost?", status="done", stage="contacted")
    lead = Lead(**(fields | overrides))
    db.add(lead)
    db.flush()
    db.add_all([
        Message(lead_id=lead.id, direction="inbound", body="What does Pro cost?", status="received",
                created_at=PAST - timedelta(minutes=5)),
        Message(lead_id=lead.id, direction="outbound", subject="Pro pricing", status="sent",
                body="Hi Neha, Pro is $49 per user per month. The LeadFlow Team", created_at=PAST),
    ])
    return lead


@pytest.fixture
def cleanup():
    ids = []
    yield ids
    with SessionLocal() as db:
        for lead_id in ids:
            if (lead := db.get(Lead, lead_id)) is not None:
                db.delete(lead)
        db.commit()


@pytest.fixture
def no_llm(monkeypatch):
    """Any LLM call fails the test: skip rules must decide without the model."""
    def boom(*args, **kwargs):
        raise AssertionError("LLM must not be called")
    monkeypatch.setattr(agent, "complete", boom)
    monkeypatch.setattr(tasks, "classify_intent", boom)


# ---------------------------------------------------------------- business hours

@pytest.mark.parametrize("given, expected", [
    (datetime(2026, 12, 1, 14, 0, tzinfo=IST), datetime(2026, 12, 1, 14, 0, tzinfo=IST)),   # Tue afternoon: keep
    (datetime(2026, 12, 1, 7, 0, tzinfo=IST), datetime(2026, 12, 1, 10, 0, tzinfo=IST)),    # too early: 10:00
    (datetime(2026, 12, 1, 20, 0, tzinfo=IST), datetime(2026, 12, 2, 10, 0, tzinfo=IST)),   # too late: next day
    (datetime(2026, 12, 4, 19, 0, tzinfo=IST), datetime(2026, 12, 7, 10, 0, tzinfo=IST)),   # Fri night: Monday
    (datetime(2026, 12, 5, 12, 0, tzinfo=IST), datetime(2026, 12, 7, 10, 0, tzinfo=IST)),   # Saturday: Monday
])
def test_next_business_time(given, expected):
    assert next_business_time(given) == expected


# ---------------------------------------------------------------- tool limits

def test_schedule_followup_respects_limit_and_business_hours(cleanup):
    with SessionLocal() as db:
        lead = make_lead(db)
        cleanup.append(lead.id)
        friday_5pm = datetime(2026, 12, 4, 17, 0, tzinfo=IST)
        ctx = AgentContext(db=db, lead=lead, run=AgentRun(), intent="pricing", now=friday_5pm)

        result = schedule_followup(ctx, ScheduleFollowupArgs(days=1, note="nudge"))
        assert result["scheduled_for"] == "Monday 7 December, 10:00 IST"  # Saturday moved to Monday

        ctx.followups_used = MAX_FOLLOWUPS
        with pytest.raises(ToolError, match="Limit reached"):
            schedule_followup(ctx, ScheduleFollowupArgs(days=3, note="one more"))
        db.commit()


def test_followup_emails_must_be_short(cleanup):
    with SessionLocal() as db:
        lead = make_lead(db)
        cleanup.append(lead.id)
        db.commit()
        ctx = AgentContext(db=db, lead=lead, run=AgentRun(), intent="pricing", trigger="followup")
        with pytest.raises(ToolError, match="maximum is 100"):
            draft_reply(ctx, DraftReplyArgs(subject="Re: Pro pricing", body="word " * 110))


# ---------------------------------------------------------------- scheduler

def test_scheduler_claims_only_due_and_idle(monkeypatch, cleanup):
    queued = []
    monkeypatch.setattr(tasks, "enqueue_followup", lambda lid, aid: queued.append(aid) or "job")
    with SessionLocal() as db:
        idle, busy = make_lead(db), make_lead(db, status="processing")
        cleanup += [idle.id, busy.id]
        due = ScheduledAction(lead_id=idle.id, due_at=PAST, note="due")
        future = ScheduledAction(lead_id=idle.id, due_at=datetime.now(IST) + timedelta(days=2), note="later")
        busy_due = ScheduledAction(lead_id=busy.id, due_at=PAST, note="lead busy")
        db.add_all([due, future, busy_due])
        db.commit()
        ids = (due.id, future.id, busy_due.id, idle.id)

    assert scheduler.run_once(only_lead_ids=cleanup) == 1

    with SessionLocal() as db:
        due, future, busy_due, idle = (db.get(ScheduledAction, ids[0]), db.get(ScheduledAction, ids[1]),
                                       db.get(ScheduledAction, ids[2]), db.get(Lead, ids[3]))
        assert queued == [due.id]
        assert (due.status, future.status, busy_due.status) == ("queued", "pending", "pending")
        assert idle.status == "new"  # blocks a parallel reply job


# ---------------------------------------------------------------- skip rules (no LLM)

def _queued_followup(db, lead) -> int:
    action = ScheduledAction(lead_id=lead.id, due_at=PAST, note="nudge", status="queued",
                             created_at=PAST + timedelta(minutes=1))
    db.add(action)
    db.commit()
    return action.id


def test_followup_skipped_when_lead_replied(no_llm, cleanup):
    with SessionLocal() as db:
        lead = make_lead(db)
        cleanup.append(lead.id)
        action_id = _queued_followup(db, lead)
        db.add(Message(lead_id=lead.id, direction="inbound", body="Sorry for the delay!", status="received"))
        db.commit()
        lead_id = lead.id

    tasks.process_followup(lead_id, action_id)

    with SessionLocal() as db:
        action = db.get(ScheduledAction, action_id)
        assert action.status == "skipped" and "replied" in action.skip_reason
        assert db.get(Lead, lead_id).status == "done"


@pytest.mark.parametrize("stage", ["meeting_booked", "disqualified", "escalated"])
def test_followup_skipped_for_closed_stages(no_llm, cleanup, stage):
    with SessionLocal() as db:
        lead = make_lead(db, stage=stage)
        cleanup.append(lead.id)
        action_id = _queued_followup(db, lead)
        lead_id = lead.id

    tasks.process_followup(lead_id, action_id)

    with SessionLocal() as db:
        action = db.get(ScheduledAction, action_id)
        assert action.status == "skipped" and stage in action.skip_reason


def test_followup_skipped_after_max_nudges(no_llm, cleanup):
    with SessionLocal() as db:
        lead = make_lead(db)
        cleanup.append(lead.id)
        db.add_all([ScheduledAction(lead_id=lead.id, due_at=PAST, status="done", created_at=PAST)
                    for _ in range(MAX_FOLLOWUPS)])
        action_id = _queued_followup(db, lead)
        lead_id = lead.id

    tasks.process_followup(lead_id, action_id)

    with SessionLocal() as db:
        assert "already sent" in db.get(ScheduledAction, action_id).skip_reason


# ---------------------------------------------------------------- full follow-up run

def test_followup_sends_a_nudge(monkeypatch, cleanup):
    briefs = []
    replies = [
        LLMReply({"role": "assistant", "content": None, "tool_calls": [call(
            "draft_reply", subject="Re: Pro pricing",
            body="Hi Neha, just checking in. Happy to show you a quick demo whenever suits. The LeadFlow Team")]},
            10, 100),
        LLMReply({"role": "assistant", "content": "Sent a short nudge."}, 10, 50),
    ]

    def fake_complete(messages, tools=None):
        briefs.append(messages[1]["content"])
        return replies.pop(0)

    monkeypatch.setattr(agent, "complete", fake_complete)
    monkeypatch.setattr(tasks, "classify_intent",
                        lambda text: {"intent": "pricing", "confidence": 0.9, "latency_ms": 5})
    with SessionLocal() as db:
        lead = make_lead(db)
        cleanup.append(lead.id)
        action_id = _queued_followup(db, lead)
        lead_id = lead.id

    tasks.process_followup(lead_id, action_id)

    with SessionLocal() as db:
        lead = db.get(Lead, lead_id)
        assert db.get(ScheduledAction, action_id).status == "done"
        assert lead.status == "done" and lead.stage == "contacted"  # a nudge doesn't change the stage
        assert [m.direction for m in lead.messages] == ["inbound", "outbound", "outbound"]
        run = db.scalar(select(AgentRun).where(AgentRun.lead_id == lead_id))
        assert run.trigger == "followup" and run.outcome == "reply_drafted"
    assert f"follow-up 1 of max {MAX_FOLLOWUPS}" in briefs[0]
    assert "Pro is $49" in briefs[0]  # the agent saw the earlier email
