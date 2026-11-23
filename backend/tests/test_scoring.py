"""Scoring tests. Need ml/model.joblib (python ml/train_model.py)."""

import pytest

from app.scoring import label_for, score_lead

ENGAGED = {"source": "Reference", "last_activity": "SMS Sent",
           "total_visits": 6, "time_on_site": 1500, "pages_per_visit": 3}
COLD = {"source": "Olark Chat", "last_activity": "Email Bounced",
        "total_visits": 0, "time_on_site": 0, "pages_per_visit": 0}
MISSING_AND_UNKNOWN = {"source": "Carrier Pigeon", "last_activity": None,
                       "total_visits": None, "time_on_site": None, "pages_per_visit": None}


@pytest.mark.parametrize("lead", [ENGAGED, COLD, MISSING_AND_UNKNOWN])
def test_score_is_between_0_and_100_with_matching_label(lead):
    score, label = score_lead(lead)
    assert 0 <= score <= 100
    assert label == label_for(score)  # label always agrees with the thresholds


def test_engaged_lead_scores_higher_than_cold_lead():
    assert score_lead(ENGAGED)[0] > score_lead(COLD)[0]


@pytest.mark.parametrize("score, expected", [
    (100, "hot"), (70, "hot"), (69.9, "warm"), (40, "warm"), (39.9, "cold"), (0, "cold"),
])
def test_label_thresholds(score, expected):
    assert label_for(score) == expected
