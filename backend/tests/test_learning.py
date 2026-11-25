"""Phase 14: learning loop. Reviewer lessons -> agent prompt; outcomes -> labels -> retraining.
No real LLM calls. Tests share the dev database, so they only assert on rows they created."""

import json
import shutil
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import agent, learning, tasks
from app.db import SessionLocal
from app.llm import LLMReply
from app.main import app
from app.models import AgentRun, Lead, Message, ScheduledAction
from app.tools import IST
from ml import retrain

client = TestClient(app)


@pytest.fixture
def lead_id():
    with SessionLocal() as db:
        lead = Lead(name="Lena Test", email=f"learn-{uuid.uuid4().hex[:8]}@example.com",
                    message="Pro price?", source="Google", status="done", stage="contacted")
        db.add(lead)
        db.commit()
        new_id = lead.id
    yield new_id
    with SessionLocal() as db:
        db.delete(db.get(Lead, new_id))
        db.commit()


def add_reviewed(db, lead_id, status, note, edited=False, minutes_ahead=0):
    """A reviewed outbound email. reviewed_at in the future puts it first in 'newest first'."""
    db.add(Message(lead_id=lead_id, direction="outbound", subject="Re: pricing", body="Draft",
                   status=status, review_note=note, edited=edited,
                   reviewed_at=datetime.now(IST) + timedelta(days=1, minutes=minutes_ahead)))


# ---------------------------------------------------------------- 1. reviewer lessons

def test_lessons_come_from_rejections_and_edits_not_plain_approvals(lead_id):
    tag = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        add_reviewed(db, lead_id, "rejected", f"too pushy {tag}", minutes_ahead=3)
        add_reviewed(db, lead_id, "sent", f"shorten it {tag}", edited=True, minutes_ahead=2)
        add_reviewed(db, lead_id, "sent", f"looks right {tag}", minutes_ahead=1)  # approval: no lesson
        db.commit()
        lessons = learning.recent_lessons(db, limit=10)
    mine = [lesson for lesson in lessons if tag in lesson]
    assert mine == [f"Rejected: too pushy {tag}", f"Edited by a human before sending: shorten it {tag}"]


def test_lessons_are_deduplicated_capped_and_limited(lead_id):
    tag = uuid.uuid4().hex[:6]
    with SessionLocal() as db:
        add_reviewed(db, lead_id, "rejected", f"Same NOTE {tag}", minutes_ahead=5)
        add_reviewed(db, lead_id, "rejected", f"same note {tag}", minutes_ahead=4)   # duplicate
        add_reviewed(db, lead_id, "rejected", f"{tag} " + "x" * 500, minutes_ahead=3)
        db.commit()
        lessons = learning.recent_lessons(db, limit=2)
    assert lessons[0] == f"Rejected: Same NOTE {tag}"
    assert lessons[1].startswith(f"Rejected: {tag} x")
    assert len(lessons[1]) <= len("Rejected: ") + learning.MAX_LESSON_CHARS


def test_lessons_block_says_rules_win():
    assert learning.lessons_block([]) == ""
    block = learning.lessons_block(["Rejected: too pushy"])
    assert "- Rejected: too pushy" in block and "the rules win" in block


def test_agent_prompt_contains_lessons_and_run_records_them(lead_id, monkeypatch):
    seen = []

    def fake_complete(messages, tools=None):
        seen.append(messages[0]["content"])
        return LLMReply({"role": "assistant", "content": "thinking"}, 5, 10)  # never decides

    monkeypatch.setattr(agent, "recent_lessons", lambda db: ["Rejected: never mention competitors"])
    monkeypatch.setattr(agent, "complete", fake_complete)
    with SessionLocal() as db:
        run, _ = agent.run_agent(db, db.get(Lead, lead_id), 50.0, "warm",
                                 {"intent": "pricing", "confidence": 0.9})
        assert run.lessons_used == ["Rejected: never mention competitors"]
    assert "- Rejected: never mention competitors" in seen[0]
    assert seen[0].startswith(agent.SYSTEM_PROMPT)  # lessons are ADDED, the rules stay first


def test_editing_a_draft_keeps_the_agents_original(lead_id):
    with SessionLocal() as db:
        draft = Message(lead_id=lead_id, direction="outbound", subject="Hi", body="Agent wrote this",
                        status="pending_approval")
        db.add(draft)
        db.commit()
        draft_id = draft.id
    body = client.post(f"/messages/{draft_id}/approve",
                       json={"body": "Human wrote this", "note": "warmer tone"}).json()
    assert body["status"] == "sent" and body["edited"] is True
    assert body["body"] == "Human wrote this" and body["original_body"] == "Agent wrote this"


# ---------------------------------------------------------------- 2. outcome labels

@pytest.mark.parametrize("stage, converted, expected", [
    ("meeting_booked", None, 1),
    ("disqualified", None, 0),
    ("contacted", None, None),   # no reply yet is NOT a negative
    ("escalated", None, None),
    ("contacted", True, 1),      # the sales team's real outcome wins...
    ("meeting_booked", False, 0),  # ...even over a booked demo
])
def test_label_for(stage, converted, expected):
    assert learning.label_for(Lead(stage=stage, converted=converted)) == expected


def test_recording_an_outcome_closes_the_deal(lead_id):
    with SessionLocal() as db:
        action = ScheduledAction(lead_id=lead_id, kind="followup", status="pending",
                                 due_at=datetime.now(IST) + timedelta(days=3))
        db.add(action)
        db.commit()
        action_id = action.id
    response = client.post(f"/leads/{lead_id}/outcome", json={"converted": True, "note": "signed Pro"})
    assert response.status_code == 200 and response.json()["converted"] is True
    with SessionLocal() as db:
        action = db.get(ScheduledAction, action_id)
        assert action.status == "cancelled" and "won" in action.skip_reason
        action.status = "queued"  # even if the scheduler had already claimed it:
        assert tasks.followup_skip_reason(db, db.get(Lead, lead_id), action).startswith("deal closed")
        assert any(lead.id == lead_id and label == 1 for lead, label in learning.labelled_leads(db))


def test_learning_endpoint():
    body = client.get("/learning").json()
    assert set(body["labels"]) == {"positive", "negative", "unlabelled", "from_sales_team"}
    assert body["min_labels_to_retrain"] == retrain.MIN_NEW_LABELS


# ---------------------------------------------------------------- 3. retraining

def test_promotion_rule():
    champ = {"benchmark_auc": 0.850, "platform_auc": 0.70}
    assert retrain.should_promote(champ, {"benchmark_auc": 0.848, "platform_auc": 0.75})[0]      # tiny drop ok
    assert not retrain.should_promote(champ, {"benchmark_auc": 0.80, "platform_auc": 0.90})[0]   # benchmark worse
    assert not retrain.should_promote(champ, {"benchmark_auc": 0.86, "platform_auc": 0.65})[0]   # our leads worse
    assert retrain.should_promote({"benchmark_auc": 0.85, "platform_auc": None},
                                  {"benchmark_auc": 0.85, "platform_auc": None})[0]


def test_platform_split_is_stable_by_lead_id():
    import pandas as pd
    df = pd.DataFrame({"lead_id": range(1, 21)})
    train, holdout = retrain.split_platform(df)
    assert list(holdout["lead_id"]) == [4, 8, 12, 16, 20]       # same leads every time
    assert len(train) + len(holdout) == 20


def test_too_few_labels_leaves_the_model_alone(tmp_path):
    history = tmp_path / "history.json"
    with SessionLocal() as db:
        entry = retrain.retrain(db, min_labels=10**6, history_path=history,
                                model_path=tmp_path / "never_read.joblib")
    assert entry["promoted"] is False and "need at least" in entry["reason"]
    assert json.loads(history.read_text(encoding="utf-8"))[0]["reason"] == entry["reason"]


def test_full_retrain_on_copies(tmp_path):
    """Trains a real challenger (a few seconds) against a COPY of the model, never the real file."""
    model = tmp_path / "model.joblib"
    shutil.copy2(retrain.MODEL_PATH, model)
    with SessionLocal() as db:
        entry = retrain.retrain(db, min_labels=0, model_path=model, archive_dir=tmp_path / "archive",
                                history_path=tmp_path / "history.json")
    # The champion is the Phase 2 model: its benchmark score must match Phase 2's metrics.
    assert entry["champion"]["benchmark_auc"] == pytest.approx(0.85, abs=0.01)
    assert entry["challenger"]["benchmark_auc"] > 0.8
    if entry["promoted"]:
        assert (tmp_path / "archive" / entry["archived_previous"]).exists()
