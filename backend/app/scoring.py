"""Score a lead with the trained ML model: probability of converting (0-100) + hot/warm/cold label."""

from functools import lru_cache
from pathlib import Path

import joblib
import pandas as pd

MODEL_PATH = Path(__file__).resolve().parents[1] / "ml" / "model.joblib"

HOT_THRESHOLD = 70   # score >= 70  -> hot
WARM_THRESHOLD = 40  # 40 <= score < 70 -> warm, below 40 -> cold

# Our database field name -> the column name the model was trained on.
FIELD_TO_FEATURE = {
    "source": "Lead Source",
    "last_activity": "Last Activity",
    "total_visits": "TotalVisits",
    "time_on_site": "Total Time Spent on Website",
    "pages_per_visit": "Page Views Per Visit",
}


def load_model():
    """Return the trained model, loaded from disk only when needed.
    The cache key is the file's modification time: while the file is unchanged, every call gets
    the same object (loading 7 MB per request would be slow). When ml/retrain.py promotes a new
    model, the time changes, so the running API and worker pick it up without a restart."""
    if not MODEL_PATH.exists():
        raise FileNotFoundError(f"{MODEL_PATH} not found. Run: python ml/train_model.py")
    return _load(MODEL_PATH.stat().st_mtime_ns)


@lru_cache(maxsize=1)  # maxsize=1: keep only the newest model in memory
def _load(modified_ns: int):
    return joblib.load(MODEL_PATH)


def label_for(score: float) -> str:
    if score >= HOT_THRESHOLD:
        return "hot"
    if score >= WARM_THRESHOLD:
        return "warm"
    return "cold"


def score_lead(lead) -> tuple[float, str]:
    """Return (score 0-100, label). `lead` can be a dict or any object with the same
    attribute names (our SQLAlchemy Lead or a Pydantic schema)."""
    def get(field):
        return lead.get(field) if isinstance(lead, dict) else getattr(lead, field, None)

    # One-row DataFrame with the training column names. Missing values (None) are fine:
    # the pipeline's imputers fill them exactly as during training.
    row = pd.DataFrame([{feature: get(field) for field, feature in FIELD_TO_FEATURE.items()}])

    probability = load_model().predict_proba(row)[0, 1]  # P(converted = 1)
    score = round(float(probability) * 100, 1)
    return score, label_for(score)
