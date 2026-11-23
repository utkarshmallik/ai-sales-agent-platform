"""Phase 9: conversations, replies, booking. Fake LLM, real Postgres."""

import json
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app import agent, tasks
from app.db import SessionLocal
from app.llm import LLMReply
from app.main import app
from app.migrations import backfill_conversations
from app.models import AgentRun, Lead, Meeting, Message, ScheduledAction
from app.tools import IST, AgentContext, BookMeetingArgs, ToolError, book_meeting


def future_weekday(days: int, hour: int, minute: int = 0) -> datetime:
    """A working-day slot roughly `days` from now (skips weekends)."""
    day = datetime.now(IST).date() + timedelta(days=days)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST)


def call(name, **arguments):
    return {"id": f"call_{uuid.uuid4().hex[:6]}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments, default=str)}}


@pytest.fixture
def lead_id():
    with SessionLocal() as db:
        lead = Lead(name="Ravi Test", email=f"conv-{uuid.uuid4().hex[:8]}@example.com", company="Test Co",
                    source="Google", last_activity="Email Opened", total_visits=5, time_on_site=1200,
                    pages_per_visit=3.0, message="Can I see a demo?", status="done", stage="contacted")
        db.add(lead)
        db.flush()
        db.add_all([
            Message(lead_id=lead.id, direction="inbound", body="Can I see a demo?", status="received"),
            Message(lead_id=lead.id, direction="outbound", subject="Demo slots", status="sent",
                    body="Hi Ravi, here are slots. The LeadFlow Team"),
        ])
        db.add(ScheduledAction(lead_id=lead.id, due_at=datetime.now(IST) + timedelta(days=3), note="nudge"))
        db.commit()
        new_id = lead.id
    yield new_id
    with SessionLocal() as db:
        db.execute(delete(Meeting).where(Meeting.lead_id == new_id))  # meetings outlive leads (SET NULL)
        db.delete(db.get(Lead, new_id))
        db.commit()


# ---------------------------------------------------------------- API

def test_reply_endpoint_saves_message_and_queues_job(lead_id, monkeypatch):
    queued = []
    monkeypatch.setattr(tasks, "enqueue_reply", lambda lid, mid: queued.append((lid, mid)) or "job")
    with TestClient(app) as client:
        response = client.post(f"/leads/{lead_id}/messages", json={"body": "Tuesday works for us!"})
        assert response.status_code == 202
        thread = client.get(f"/leads/{lead_id}/messages").json()

    assert [m["direction"] for m in thread] == ["inbound", "outbound", "inbound"]
    assert thread[-1]["body"] == "Tuesday works for us!"
    assert queued == [(lead_id, thread[-1]["id"])]


def test_reply_rejected_while_agent_is_busy(lead_id, monkeypatch):
    monkeypatch.setattr(tasks, "enqueue_reply", lambda *a: "job")
    with SessionLocal() as db:
        db.get(Lead, lead_id).status = "processing"
        db.commit()
    with TestClient(app) as client:
        assert client.post(f"/leads/{lead_id}/messages", json={"body": "hello"}).status_code == 409


# ---------------------------------------------------------------- full reply job

def test_reply_accepting_slot_books_meeting_and_confirms(lead_id, monkeypatch):
    slot = future_weekday(10, 17, 30)
    prompts = []
    replies = [
        LLMReply({"role": "assistant", "content": None,
                  "tool_calls": [call("book_meeting", start=slot.isoformat())]}, 10, 100),
        LLMReply({"role": "assistant", "content": None, "tool_calls": [call(
            "draft_reply", subject="Demo confirmed",
            body=f"Hi Ravi, you're booked for {slot.day} {slot.strftime('%B')} at 17:30 IST "
                 f"for 30 minutes. The LeadFlow Team")]}, 10, 100),
        LLMReply({"role": "assistant", "content": "Booked the demo and confirmed it."}, 10, 50),
    ]

    def fake_complete(messages, tools=None):
        prompts.append(messages[1]["content"])  # the brief the agent saw
        return replies.pop(0)

    monkeypatch.setattr(agent, "complete", fake_complete)
    monkeypatch.setattr(tasks, "classify_intent",
                        lambda text: {"intent": "demo_request", "confidence": 0.9, "latency_ms": 5})
    with SessionLocal() as db:
        reply = Message(lead_id=lead_id, direction="inbound", body="That last slot works!", status="received")
        db.add(reply)
        db.commit()
        reply_id = reply.id

    tasks.process_reply(lead_id, reply_id)

    with SessionLocal() as db:
        lead = db.get(Lead, lead_id)
        assert lead.status == "done" and lead.stage == "meeting_booked"
        meeting = db.scalar(select(Meeting).where(Meeting.lead_id == lead_id, Meeting.status == "booked"))
        assert meeting.starts_at == slot
        assert lead.messages[-1].direction == "outbound" and "17:30" in lead.messages[-1].body
        followups = db.scalars(select(ScheduledAction).where(ScheduledAction.lead_id == lead_id)).all()
        assert all(f.status == "cancelled" for f in followups)  # they replied: no nudge
        run = db.scalar(select(AgentRun).where(AgentRun.lead_id == lead_id))
        assert run.trigger == "reply" and run.outcome == "reply_drafted"

    # Memory: the agent saw the earlier thread AND the new reply.
    assert "here are slots" in prompts[0] and "That last slot works!" in prompts[0]


# ---------------------------------------------------------------- booking rules

def _ctx(db, lead_id):
    return AgentContext(db=db, lead=db.get(Lead, lead_id), run=AgentRun(), intent="demo_request")


@pytest.mark.parametrize("bad_start, error", [
    (lambda: datetime.now(IST) - timedelta(days=1), "past"),
    (lambda: future_weekday(5, 20, 0), "9:00-18:00"),        # after hours
    (lambda: future_weekday(5, 10, 15), ":00 or :30"),       # odd minute
    (lambda: future_weekday(5, 11).replace(tzinfo=None), "timezone"),
])
def test_book_meeting_rejects_invalid_times(lead_id, bad_start, error):
    with SessionLocal() as db:
        with pytest.raises(ToolError, match=error):
            book_meeting(_ctx(db, lead_id), BookMeetingArgs(start=bad_start()))


def test_book_meeting_rejects_weekend(lead_id):
    day = datetime.now(IST).date() + timedelta(days=3)
    while day.weekday() != 5:  # next Saturday
        day += timedelta(days=1)
    with SessionLocal() as db:
        with pytest.raises(ToolError, match="Mon-Fri"):
            book_meeting(_ctx(db, lead_id), BookMeetingArgs(start=datetime(day.year, day.month, day.day, 11, tzinfo=IST)))


def test_no_double_booking(lead_id):
    slot = future_weekday(11, 17, 0)
    with SessionLocal() as db:
        book_meeting(_ctx(db, lead_id), BookMeetingArgs(start=slot))
        db.commit()
    with SessionLocal() as db:
        with pytest.raises(ToolError, match="taken"):
            book_meeting(_ctx(db, lead_id), BookMeetingArgs(start=slot))


# ---------------------------------------------------------------- migration

def test_backfill_creates_thread_once():
    with SessionLocal() as db:
        lead = Lead(name="Old Lead", email=f"old-{uuid.uuid4().hex[:8]}@example.com",
                    message="Old question", status="done")
        db.add(lead)
        db.commit()
        lead_id = lead.id
        try:
            backfill_conversations(db)
            assert [m.body for m in db.get(Lead, lead_id).messages] == ["Old question"]
            backfill_conversations(db)  # second run must not duplicate
            db.expire_all()
            assert len(db.get(Lead, lead_id).messages) == 1
        finally:
            db.delete(db.get(Lead, lead_id))
            db.commit()
