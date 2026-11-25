"""Phase 12: the evaluation code and the answer keys themselves are tested."""

import json

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.models import DocChunk
from app.tools import TOOLS
from evals import datasets, metrics
from evals.report import write_report
from evals.run import INTENT_LABELS


# ---------------------------------------------------------------- metric functions

def test_first_hit_rank():
    results = [{"doc_name": "faq.md", "chunk_text": "UPI accepted"},
               {"doc_name": "pricing.md", "chunk_text": "Pro is $49 per user"}]
    assert metrics.first_hit_rank(results, ["pricing.md"], "$49") == 2
    assert metrics.first_hit_rank(results, ["pricing.md"], "UPI") is None      # right phrase, wrong doc
    assert metrics.first_hit_rank(results, ["faq.md"], "upi") == 1              # case-insensitive


def test_retrieval_metrics():
    m = metrics.retrieval_metrics([1, 2, None, 4])
    assert m["hit@1"] == 0.25 and m["hit@3"] == 0.5 and m["hit@5"] == 0.75
    assert m["mrr"] == pytest.approx((1 + 0.5 + 0 + 0.25) / 4)


def test_intent_metrics_with_unknown_prediction():
    m = metrics.intent_metrics(["pricing", "spam", "later"], ["pricing", "spam", "unknown"],
                               ["pricing", "spam", "later"])
    assert m["accuracy"] == pytest.approx(2 / 3)
    assert m["per_label"]["later"]["recall"] == 0
    assert m["confusion_labels"][-1] == "unknown"   # extra column for the unexpected prediction
    assert m["confusion"][2][3] == 1                # true later -> predicted unknown


def test_judge_scenario():
    s = {"accept": ["reply_drafted"], "must_call": ["search_product_docs"], "must_not_call": ["book_meeting"]}
    assert metrics.judge_scenario(s, "reply_drafted", ["search_product_docs", "draft_reply"])["passed"]
    assert metrics.judge_scenario(s, "reply_drafted", ["draft_reply"])["missing_tools"] == ["search_product_docs"]
    assert not metrics.judge_scenario(s, "escalated", ["search_product_docs"])["passed"]
    assert metrics.judge_scenario(s, "reply_drafted", ["search_product_docs", "book_meeting"])["forbidden_tools"]


# ---------------------------------------------------------------- the answer keys

def test_every_retrieval_label_exists_in_the_ingested_docs():
    """If a label's phrase isn't in any chunk of its expected doc, the metric would be wrong."""
    with SessionLocal() as db:
        chunks = db.execute(select(DocChunk.doc_name, DocChunk.chunk_text)).all()
    assert chunks, "No doc chunks: run POST /admin/ingest first"
    for case in datasets.RETRIEVAL_CASES:
        assert any(doc in case["docs"] and case["must_contain"].lower() in text.lower()
                   for doc, text in chunks), f"label not found in docs: {case}"


def test_intent_and_agent_labels_are_valid():
    assert {label for _, label in datasets.INTENT_CASES} == set(INTENT_LABELS)
    outcomes = {"reply_drafted", "escalated", "disqualified"}
    for s in datasets.AGENT_SCENARIOS:
        assert set(s["accept"]) <= outcomes, s["id"]
        assert set(s["must_call"]) | set(s["must_not_call"]) <= set(TOOLS), s["id"]
    assert len({s["id"] for s in datasets.AGENT_SCENARIOS}) == len(datasets.AGENT_SCENARIOS)


# ---------------------------------------------------------------- report

def test_saved_errors_never_contain_account_ids():
    """Results are committed to git, so provider account ids in error messages are redacted."""
    from evals.run import _error_text
    text = _error_text(RuntimeError("Rate limit in organization `org_01abcXYZ` on tokens per day"), 500)
    assert "org_01abcXYZ" not in text and "org_[redacted]" in text
    assert text.startswith("RuntimeError: ")


def test_evals_endpoint_serves_summaries(tmp_path, monkeypatch):
    """The dashboard's Learning & evals tab reads GET /evals (Phase 13)."""
    from fastapi.testclient import TestClient
    from app import main
    (tmp_path / "intent.json").write_text(json.dumps(
        {"summary": {"n": 2, "accuracy": 0.5, "per_label": {}}, "cases": []}), encoding="utf-8")
    monkeypatch.setattr(main, "EVAL_RESULTS_DIR", tmp_path)
    body = TestClient(main.app).get("/evals").json()
    assert body == {"retrieval": None, "intent": {"n": 2, "accuracy": 0.5}, "agent": None}


def test_report_renders_from_results(tmp_path):
    results = tmp_path / "results"
    results.mkdir()
    (results / "retrieval.json").write_text(json.dumps({
        "summary": {"n": 2, "hit@1": 0.5, "hit@3": 1.0, "hit@5": 1.0, "mrr": 0.75},
        "cases": [{"q": "q1", "docs": ["faq.md"], "rank": 1, "top": []},
                  {"q": "q2", "docs": ["pricing.md"], "rank": 2, "top": ["faq.md (0.4)"]}]}))
    report = write_report(results, {"reviewed": 2, "approved": 1, "approved_with_edits": 1,
                                    "rejected": 1, "auto_sent_without_review": 5}).read_text(encoding="utf-8")
    assert "| 50% | 100% | 100% | 0.750 |" in report
    assert "| q2 | pricing.md | 2 |" in report
    assert "Human review" in report
