"""Phase 14: retrain the lead-scoring model with the platform's OWN outcomes.

The model from Phase 2 learned from an old public dataset. Every lead our agent handles is a
new example once we know how it ended (app/learning.py decides the label). This script:

  1. collects labelled leads from our database (refuses if there are too few)
  2. trains a CHALLENGER: the same recipe as the current model (the CHAMPION), on the
     original training data plus our leads
  3. scores both on the SAME tests:
       - benchmark: the fixed Phase 2 test set (did the challenger get worse?)
       - platform holdout: our own leads that neither model trained on
  4. promotes the challenger only if it is not worse; the old model is archived first
  5. writes every attempt (promoted or not) to retrain_history.json

Run from the backend folder:
    python -m ml.retrain                 # real run
    python -m ml.retrain --dry-run       # compare only, never replace the model
    python -m ml.retrain --min-labels 0  # demo with very little data (not for production!)
"""

import argparse
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split

from app.db import SessionLocal
from app.learning import label_counts, labelled_leads
from app.scoring import FIELD_TO_FEATURE
from ml.train_model import CATEGORICAL, DATA_PATH, MODEL_PATH, NUMERIC, RANDOM_STATE, TARGET, load_and_clean

ML_DIR = Path(__file__).resolve().parent
ARCHIVE_DIR = ML_DIR / "archive"                  # old champions, for rollback (git-ignored)
HISTORY_PATH = ML_DIR / "retrain_history.json"

MIN_NEW_LABELS = 30   # below this, a few odd leads could swing the model: don't retrain
PLATFORM_WEIGHT = 3.0  # one of OUR leads counts like 3 dataset rows: it is more like future leads
MAX_AUC_DROP = 0.005   # allowed benchmark drop (random noise between two forests is ~0.002)
HOLDOUT_EVERY = 4      # lead.id % 4 == 0 -> platform test set (~25%)


def platform_frame(db) -> pd.DataFrame:
    """Our labelled leads as rows with the SAME column names the model was trained on."""
    rows = [{**{feature: getattr(lead, field) for field, feature in FIELD_TO_FEATURE.items()},
             TARGET: label, "lead_id": lead.id}
            for lead, label in labelled_leads(db)]
    df = pd.DataFrame(rows, columns=CATEGORICAL + NUMERIC + [TARGET, "lead_id"])
    # None -> NaN, so the pipeline's imputers treat it exactly like a gap in the CSV.
    df[CATEGORICAL] = df[CATEGORICAL].astype("object").where(df[CATEGORICAL].notna(), np.nan)
    return df


def split_platform(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split by lead id, not at random: a lead stays on the same side in every retrain, so a lead
    the champion trained on last time can never be used to test it this time."""
    is_holdout = df["lead_id"] % HOLDOUT_EVERY == 0
    return df[~is_holdout], df[is_holdout]


def auc(model, X: pd.DataFrame, y: pd.Series) -> float | None:
    """ROC-AUC needs at least one positive and one negative; otherwise it can't be computed."""
    if len(X) == 0 or y.nunique() < 2:
        return None
    return round(float(roc_auc_score(y, model.predict_proba(X)[:, 1])), 4)


def should_promote(champion: dict, challenger: dict) -> tuple[bool, str]:
    """The promotion rule, kept separate so it is easy to test and explain.
    1) Never accept a model that got clearly worse on the fixed benchmark.
    2) If our own holdout can be scored, the challenger must be at least as good there too."""
    if challenger["benchmark_auc"] < champion["benchmark_auc"] - MAX_AUC_DROP:
        return False, (f"benchmark ROC-AUC dropped {champion['benchmark_auc']} -> "
                       f"{challenger['benchmark_auc']} (more than {MAX_AUC_DROP})")
    champ_p, chall_p = champion["platform_auc"], challenger["platform_auc"]
    if champ_p is not None and chall_p is not None and chall_p < champ_p:
        return False, f"worse on our own holdout leads ({champ_p} -> {chall_p})"
    if chall_p is None:
        return True, "not worse on the benchmark (holdout too small to score, so the benchmark decided)"
    return True, "not worse on the benchmark and at least as good on our own holdout leads"


def log_attempt(entry: dict, history_path: Path) -> None:
    history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else []
    history.append(entry)
    history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")


def retrain(db, min_labels: int = MIN_NEW_LABELS, dry_run: bool = False,
            model_path: Path = MODEL_PATH, archive_dir: Path = ARCHIVE_DIR,
            history_path: Path = HISTORY_PATH) -> dict:
    now = datetime.now(timezone.utc)
    entry = {"at": now.isoformat(timespec="seconds"), "labels": label_counts(db),
             "dry_run": dry_run, "promoted": False}

    platform = platform_frame(db)
    if len(platform) < min_labels:
        entry["reason"] = f"only {len(platform)} labelled leads; need at least {min_labels}. Model unchanged."
        log_attempt(entry, history_path)
        return entry

    # The SAME split as Phase 2 (same seed), so the benchmark test set is identical every time.
    df = load_and_clean(DATA_PATH)
    X_train, X_test, y_train, y_test = train_test_split(
        df[CATEGORICAL + NUMERIC], df[TARGET], test_size=0.2, stratify=df[TARGET], random_state=RANDOM_STATE)
    p_train, p_test = split_platform(platform)

    champion_model = joblib.load(model_path)
    # clone = same pipeline and hyperparameters, but untrained: only the DATA changes.
    challenger_model = clone(champion_model)
    X = pd.concat([X_train, p_train[CATEGORICAL + NUMERIC]], ignore_index=True)
    y = pd.concat([y_train, p_train[TARGET]], ignore_index=True).astype(int)
    weights = np.concatenate([np.ones(len(X_train)), np.full(len(p_train), PLATFORM_WEIGHT)])
    # "model__sample_weight" = pass sample_weight to the pipeline step named "model".
    challenger_model.fit(X, y, model__sample_weight=weights)

    p_X, p_y = p_test[CATEGORICAL + NUMERIC], p_test[TARGET].astype(int)
    entry["champion"] = {"benchmark_auc": auc(champion_model, X_test, y_test), "platform_auc": auc(champion_model, p_X, p_y)}
    entry["challenger"] = {"benchmark_auc": auc(challenger_model, X_test, y_test), "platform_auc": auc(challenger_model, p_X, p_y)}
    entry["platform_train"], entry["platform_holdout"] = len(p_train), len(p_test)

    promote, entry["reason"] = should_promote(entry["champion"], entry["challenger"])
    if promote and not dry_run:
        archive_dir.mkdir(parents=True, exist_ok=True)
        archived = archive_dir / f"model_{now.strftime('%Y%m%d_%H%M%S')}.joblib"
        shutil.copy2(model_path, archived)                 # rollback = copy this file back
        tmp = model_path.with_suffix(".tmp")
        joblib.dump(challenger_model, tmp)
        # os.replace is atomic: the API/worker see the old file or the new one, never half a file.
        os.replace(tmp, model_path)
        entry["promoted"], entry["archived_previous"] = True, archived.name
    elif promote:
        entry["reason"] += " (dry run: not promoted)"
    log_attempt(entry, history_path)
    return entry


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrain the lead-scoring model with platform outcomes")
    parser.add_argument("--min-labels", type=int, default=MIN_NEW_LABELS)
    parser.add_argument("--dry-run", action="store_true", help="compare only, never replace the model")
    args = parser.parse_args()
    with SessionLocal() as db:
        entry = retrain(db, min_labels=args.min_labels, dry_run=args.dry_run)
    print(json.dumps(entry, indent=2))


if __name__ == "__main__":
    main()
