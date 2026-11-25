"""LLM-output checks. Pure Python: no LLM, no database."""

import pytest

from app.outreach import extract_numbers, find_ungrounded_numbers, parse_intent


def test_intent_validator_accepts_good_json():
    result = parse_intent('{"intent": "pricing", "confidence": 0.92, "reason": "asks for price"}')
    assert result is not None
    assert result.intent == "pricing"
    assert result.confidence == 0.92


@pytest.mark.parametrize("raw", [
    "Sure! The intent is pricing.",                                  # not JSON
    '{"intent": "buy_now", "confidence": 0.9, "reason": "x"}',        # label not allowed
    '{"intent": "pricing", "confidence": 1.7, "reason": "x"}',        # confidence > 1
    '{"intent": "pricing", "confidence": -0.1, "reason": "x"}',       # confidence < 0
    '{"intent": "pricing", "reason": "x"}',                           # missing field
    '["pricing", 0.9]',                                               # wrong JSON shape
])
def test_intent_validator_rejects_bad_output(raw):
    assert parse_intent(raw) is None


CHUNKS = [{"chunk_text": "Pro plan: $49 per user per month. Up to 25,000 contacts. 99.9% SLA."}]


def test_grounding_check_passes_when_numbers_are_in_context():
    draft = "The Pro plan is $49 per user and includes 25000 contacts with a 99.9% SLA."
    assert find_ungrounded_numbers(draft, CHUNKS) == []


def test_grounding_check_catches_wrong_price():
    draft = "The Pro plan is $39 per user per month."
    assert find_ungrounded_numbers(draft, CHUNKS) == ["39"]


def test_extract_numbers_normalises_commas():
    assert extract_numbers("25,000 contacts, $49, 99.9% and 14-day") == {"25000", "49", "99.9", "14"}


def test_extract_numbers_ignores_leading_zeros():
    # "01 December" and "1 Dec" are the same date; "09:00" and "9:00" the same time.
    assert extract_numbers("Tuesday 01 December, 09:00") == extract_numbers("Tuesday 1 Dec, 9:00")


def test_intent_validator_accepts_later():
    result = parse_intent('{"intent": "later", "confidence": 0.8, "reason": "will get back next week"}')
    assert result is not None and result.intent == "later"
