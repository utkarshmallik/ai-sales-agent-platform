"""Agent loop tests with a SCRIPTED fake LLM: no API calls, same result every run.
They test OUR code (loop, tools, guardrails, trace), not the model's intelligence;
the model's decision quality is measured separately in the evaluation phase.
Needs Postgres with ingested docs."""

import json
import uuid

import pytest
from sqlalchemy import select

from app import agent
from app.db import SessionLocal
from app.llm import LLMReply
from app.models import Lead, ScheduledAction

INTENT_PRICING = {"intent": "pricing", "confidence": 0.95}


def call(name: str, **arguments) -> dict:
    """Build one tool call in the OpenAI format."""
    return {"id": f"call_{uuid.uuid4().hex[:6]}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)}}


def tool_turn(*calls) -> LLMReply:
    return LLMReply(message={"role": "assistant", "content": None, "tool_calls": list(calls)},
                    latency_ms=10, tokens=100)


def text_turn(text: str) -> LLMReply:
    return LLMReply(message={"role": "assistant", "content": text}, latency_ms=10, tokens=50)


@pytest.fixture
def script(monkeypatch):
    """Replace the real LLM with a list of pre-written replies, returned in order."""
    replies = []
    monkeypatch.setattr(agent, "complete", lambda messages, tools=None: replies.pop(0))
    return replies


@pytest.fixture
def lead():
    with SessionLocal() as db:
        row = Lead(name="Agent Test", email=f"agent-{uuid.uuid4().hex[:8]}@example.com",
                   company="Test Co", source="Google", last_activity="Email Opened",
                   total_visits=4, time_on_site=900, pages_per_visit=2.0,
                   message="How much is the Pro plan per user?")
        db.add(row)
        db.commit()
        lead_id = row.id
    yield lead_id
    with SessionLocal() as db:
        db.delete(db.get(Lead, lead_id))  # cascades to runs, steps, scheduled actions
        db.commit()


def run(lead_id: int, intent: dict = INTENT_PRICING):
    db = SessionLocal()
    lead = db.get(Lead, lead_id)
    agent_run, ctx = agent.run_agent(db, lead, 55.0, "warm", intent)
    return db, agent_run, ctx


def test_happy_path_search_then_draft_then_followup(script, lead):
    script += [
        tool_turn(call("search_product_docs", query="Pro plan price")),
        tool_turn(call("draft_reply", subject="Pro plan pricing",
                       body="Hi, the Pro plan is $49 per user per month. The LeadFlow Team"),
                  call("schedule_followup", days=3, note="check if they want a trial")),
        text_turn("Answered the pricing question from the docs and scheduled a follow-up."),
    ]
    db, agent_run, ctx = run(lead)

    assert agent_run.status == "done"
    assert agent_run.outcome == "reply_drafted"
    assert "$49" in agent_run.draft_body
    assert [s.tool_name for s in agent_run.steps] == ["search_product_docs", "draft_reply", "schedule_followup"]
    assert all(s.ok for s in agent_run.steps)
    assert ctx.retrieved  # the chunks it used are recorded
    followups = db.scalars(select(ScheduledAction).where(ScheduledAction.lead_id == lead)).all()
    assert len(followups) == 1 and followups[0].status == "pending"
    db.close()


def test_wrong_price_is_rejected_and_agent_corrects_itself(script, lead):
    script += [
        tool_turn(call("search_product_docs", query="Pro plan price")),
        tool_turn(call("draft_reply", subject="Pricing", body="Hi, Pro is $39 per user per month. The LeadFlow Team")),
        tool_turn(call("draft_reply", subject="Pricing", body="Hi, Pro is $49 per user per month. The LeadFlow Team")),
        text_turn("Fixed the price after the check rejected it."),
    ]
    db, agent_run, ctx = run(lead)

    first_draft, second_draft = agent_run.steps[1], agent_run.steps[2]
    assert not first_draft.ok and "39" in first_draft.result["error"]   # guardrail caught it
    assert second_draft.ok
    assert agent_run.outcome == "reply_drafted" and "$49" in agent_run.draft_body
    assert ctx.draft_rejections == 1
    db.close()


def test_drafting_without_searching_docs_is_rejected(script, lead):
    script += [
        tool_turn(call("draft_reply", subject="Pricing", body="Hi, Pro is $49 per user per month. The LeadFlow Team")),
        tool_turn(call("escalate_to_human", reason="Could not verify pricing")),
        text_turn("Escalated."),
    ]
    db, agent_run, _ = run(lead)
    assert "search_product_docs first" in agent_run.steps[0].result["error"]
    assert agent_run.outcome == "escalated"
    db.close()


def test_policy_blocks_emailing_not_interested_lead(script, lead):
    script += [
        tool_turn(call("draft_reply", subject="Wait!", body="Hi, before you go, take a look at our CRM. The LeadFlow Team")),
        tool_turn(call("disqualify_lead", reason="not_interested")),
        text_turn("Lead is not interested; disqualified."),
    ]
    db, agent_run, _ = run(lead, intent={"intent": "not_interested", "confidence": 0.9})
    assert not agent_run.steps[0].ok and "must not be contacted" in agent_run.steps[0].result["error"]
    assert agent_run.outcome == "disqualified"
    assert agent_run.draft_body is None
    db.close()


def test_invalid_arguments_are_returned_to_the_model(script, lead):
    script += [
        tool_turn(call("schedule_followup", days=99, note="x")),      # days must be 1-14
        tool_turn(call("not_a_real_tool")),
        tool_turn(call("escalate_to_human", reason="Testing invalid calls")),
        text_turn("Done."),
    ]
    db, agent_run, _ = run(lead)
    assert "Invalid arguments" in agent_run.steps[0].result["error"]
    assert "Unknown tool" in agent_run.steps[1].result["error"]
    assert agent_run.outcome == "escalated"
    db.close()


def test_only_one_outcome_per_run(script, lead):
    script += [
        tool_turn(call("escalate_to_human", reason="Custom contract request"),
                  call("disqualify_lead", reason="not_a_fit")),
        text_turn("Escalated."),
    ]
    db, agent_run, _ = run(lead)
    assert agent_run.steps[0].ok and not agent_run.steps[1].ok
    assert agent_run.outcome == "escalated"
    db.close()


def test_agent_that_never_decides_is_escalated_by_safety_net(script, lead):
    script += [text_turn("Hmm, let me think."), text_turn("Still thinking.")]  # never calls a tool
    db, agent_run, _ = run(lead)
    assert agent_run.outcome == "escalated"
    assert agent_run.steps[-1].result == {"escalated": True, "by": "system"}
    db.close()


def test_meeting_slots_one_per_working_day_and_allowed_in_draft(lead):
    from datetime import datetime

    from app.models import AgentRun
    from app.tools import IST, AgentContext, ProposeSlotsArgs, propose_meeting_slots

    with SessionLocal() as db:
        ctx = AgentContext(db=db, lead=db.get(Lead, lead), run=AgentRun(), intent="demo_request",
                           now=datetime(2026, 11, 27, 10, 0, tzinfo=IST))  # a Friday
        slots = propose_meeting_slots(ctx, ProposeSlotsArgs(count=3, earliest_in_days=1))["slots"]

    days = [datetime.fromisoformat(s["start"]).date() for s in slots]
    assert len(slots) == 3
    assert len(set(days)) == 3                        # one slot per day
    assert all(d.weekday() < 5 for d in days)         # skips Saturday + Sunday
    assert "Monday 30 November" in slots[0]["label"]  # first working day after Friday
    assert {"30", "11", "0"} <= ctx.trusted_numbers     # duration + times may appear in the email
