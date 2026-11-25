"""Phase 11: fact check, contact limit, approval policy and inbox. No real LLM calls."""

import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import guardrails, tasks
from app.db import SessionLocal
from app.guardrails import FactCheckResult, judge as real_judge, needs_approval
from app.llm import LLMReply
from app.main import app
from app.models import AgentRun, Lead, Message, ScheduledAction
from app.tools import IST, MAX_EMAILS_PER_DAY, AgentContext, DraftReplyArgs, ToolError, draft_reply

PRICING_CHUNK = {"id": 15, "doc_name": "pricing.md",
                 "chunk_text": "Pro plan: $49 per user per month. Up to 25,000 contacts."}


@pytest.fixture
def lead_id():
    with SessionLocal() as db:
        lead = Lead(name="Gita Test", email=f"gr-{uuid.uuid4().hex[:8]}@example.com", message="Pro price?",
                    source="Google", status="done", stage="contacted")
        db.add(lead)
        db.commit()
        new_id = lead.id
    yield new_id
    with SessionLocal() as db:
        db.delete(db.get(Lead, new_id))
        db.commit()


def make_ctx(db, lead_id, **overrides) -> AgentContext:
    run = AgentRun(lead_id=lead_id, trigger="new_lead", status="running")
    db.add(run)
    db.flush()
    ctx = AgentContext(db=db, lead=db.get(Lead, lead_id), run=run, intent="pricing", **overrides)
    ctx.retrieved[PRICING_CHUNK["id"]] = PRICING_CHUNK
    return ctx


# ---------------------------------------------------------------- the judge itself

def _fake_complete(text):
    return lambda messages, json_mode=False, tools=None: LLMReply({"role": "assistant", "content": text}, 5, 42)


def test_judge_reports_unsupported_claims(monkeypatch):
    monkeypatch.setattr(guardrails, "complete", _fake_complete('{"unsupported_claims": ["up to 4 people can join"]}'))
    result = real_judge(["Pro plan: $49"], "Pro is $49. Up to 4 people can join.")
    assert not result.ok and result.unsupported_claims == ["up to 4 people can join"]
    assert result.tokens == 42


def test_judge_passes_clean_draft(monkeypatch):
    monkeypatch.setattr(guardrails, "complete", _fake_complete('{"unsupported_claims": []}'))
    assert real_judge(["Pro plan: $49"], "Pro is $49.").ok


@pytest.mark.parametrize("bad_output", ["looks fine to me", '{"claims": "none"}', '{"unsupported_claims": "x"}'])
def test_judge_fails_closed_on_invalid_output(monkeypatch, bad_output):
    monkeypatch.setattr(guardrails, "complete", _fake_complete(bad_output))
    assert not real_judge(["source"], "draft").ok  # unsure judge = do not send


# ---------------------------------------------------------------- draft_reply guardrails

def test_unsupported_claim_is_rejected_with_the_claim(lead_id, monkeypatch):
    seen = {}

    def strict_judge(sources, draft):
        seen["sources"] = sources
        return FactCheckResult(False, ["Pro includes free custom onboarding"], 120, 300)

    monkeypatch.setattr(guardrails, "judge", strict_judge)
    with SessionLocal() as db:
        ctx = make_ctx(db, lead_id)
        # No wrong NUMBERS here (the free number check passes), but an invented FEATURE.
        with pytest.raises(ToolError, match="Pro includes free custom onboarding"):
            draft_reply(ctx, DraftReplyArgs(subject="Pro plan",
                                            body="Hi, Pro is $49 and includes free custom onboarding."))
        assert ctx.draft_rejections == 1
        assert ctx.run.total_tokens == 120 and ctx.run.llm_calls == 1  # judge cost is tracked
        assert PRICING_CHUNK["chunk_text"] in seen["sources"]          # judge saw the retrieved docs
        db.rollback()


def test_contact_limit(lead_id):
    with SessionLocal() as db:
        db.add_all([Message(lead_id=lead_id, direction="outbound", body="hi", status="sent")
                    for _ in range(MAX_EMAILS_PER_DAY)])
        db.commit()
        ctx = make_ctx(db, lead_id)
        with pytest.raises(ToolError, match="Contact limit"):
            draft_reply(ctx, DraftReplyArgs(subject="Again", body="Hi again, just checking in. The LeadFlow Team"))
        db.rollback()


# ---------------------------------------------------------------- approval policy (plain code)

@pytest.mark.parametrize("label, body, corrected, mode, expect_approval", [
    ("cold", "Thanks, we'll be in touch. The LeadFlow Team", False, "risk_based", False),
    ("hot", "Thanks, we'll be in touch.", False, "risk_based", True),
    ("warm", "Pro is $49 per user per month.", False, "risk_based", True),
    ("warm", "Annual billing gives a 20% discount.", False, "risk_based", True),
    ("warm", "Thanks for the reply!", True, "risk_based", True),
    ("hot", "Pro is $49.", True, "full_auto", False),
    ("cold", "Thanks!", False, "review_all", True),
])
def test_needs_approval(label, body, corrected, mode, expect_approval):
    assert bool(needs_approval(label, body, corrected, mode=mode)) is expect_approval


def test_deliver_draft_sends_or_holds_and_supersedes(lead_id):
    with SessionLocal() as db:
        lead = db.get(Lead, lead_id)
        run = AgentRun(lead_id=lead_id, trigger="new_lead", status="done",
                       draft_subject="Pricing", draft_body="Pro is $49 per user per month.")
        db.add(run)
        db.flush()
        first = tasks.deliver_draft(db, lead, run, score_label="warm", was_corrected=False)
        db.flush()
        assert first.status == "pending_approval" and "quotes prices or discounts" in first.risk_reasons

        run.draft_body = "Thanks, talk soon. The LeadFlow Team"
        second = tasks.deliver_draft(db, lead, run, score_label="cold", was_corrected=False)
        db.flush()
        assert second.status == "sent" and second.sent_at is not None   # low risk: auto-sent
        assert first.status == "superseded"                              # stale draft never goes out
        db.rollback()


# ---------------------------------------------------------------- approval endpoints

def _pending(db, lead_id, body="Pro is $49 per user per month.") -> int:
    m = Message(lead_id=lead_id, direction="outbound", subject="Pricing", body=body,
                status="pending_approval", risk_reasons=["quotes prices or discounts"])
    db.add(m)
    db.commit()
    return m.id


def test_inbox_approve_with_edit_and_reject(lead_id):
    with SessionLocal() as db:
        to_approve, to_reject = _pending(db, lead_id), _pending(db, lead_id, body="Pro is $39.")

    with TestClient(app) as client:
        inbox_ids = {item["id"] for item in client.get("/approvals").json()}
        assert {to_approve, to_reject} <= inbox_ids

        approved = client.post(f"/messages/{to_approve}/approve",
                               json={"body": "Pro is $49 per user per month. Happy to help!", "note": "warmer tone"})
        assert approved.status_code == 200
        assert approved.json()["status"] == "sent" and approved.json()["edited"] is True

        rejected = client.post(f"/messages/{to_reject}/reject", json={"note": "wrong price"})
        assert rejected.json()["status"] == "rejected" and rejected.json()["review_note"] == "wrong price"

        # Already decided: can't approve again.
        assert client.post(f"/messages/{to_reject}/approve", json={}).status_code == 409


def test_followup_skipped_while_email_awaits_approval(lead_id, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("LLM must not be called")
    monkeypatch.setattr(tasks, "classify_intent", boom)
    with SessionLocal() as db:
        _pending(db, lead_id)
        past = datetime.now(IST) - timedelta(days=1)
        action = ScheduledAction(lead_id=lead_id, due_at=past, status="queued", note="nudge", created_at=past)
        db.add(action)
        db.commit()
        action_id = action.id

    tasks.process_followup(lead_id, action_id)

    with SessionLocal() as db:
        assert "awaiting human approval" in db.get(ScheduledAction, action_id).skip_reason
