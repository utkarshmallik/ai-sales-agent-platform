"""Train the lead-scoring model.

Steps: load CSV -> clean -> split 80/20 -> train Logistic Regression and Random Forest
-> compare metrics -> save the better one to model.joblib and all numbers to metrics.json.

Run from the backend folder:  python ml/train_model.py
"""

import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

# Paths are relative to THIS file, so the script works from any folder.
ML_DIR = Path(__file__).resolve().parent
DATA_PATH = ML_DIR / "data" / "Lead Scoring.csv"
MODEL_PATH = ML_DIR / "model.joblib"
METRICS_PATH = ML_DIR / "metrics.json"

TARGET = "Converted"  # 1 = lead became a customer, 0 = did not
# Only features our `leads` table also stores; otherwise the API couldn't score real leads.
CATEGORICAL = ["Lead Source", "Last Activity"]
NUMERIC = ["TotalVisits", "Total Time Spent on Website", "Page Views Per Visit"]
MISSING_LIMIT = 0.40  # drop columns that are more than 40% empty
RANDOM_STATE = 42     # fixed seed -> same split and same results every run


def load_and_clean(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)

    # "Select" is the website dropdown's default, i.e. the user chose nothing -> really missing.
    df = df.replace("Select", pd.NA)

    # Drop columns that are mostly empty: filling 40%+ of a column would mean inventing data.
    missing_share = df.isna().mean()
    dropped = missing_share[missing_share > MISSING_LIMIT].index.tolist()
    df = df.drop(columns=dropped)
    print(f"Dropped {len(dropped)} columns with >{MISSING_LIMIT:.0%} missing: {dropped}\n")

    # Same source written two ways ("google" vs "Google") should be one category.
    df["Lead Source"] = df["Lead Source"].replace({"google": "Google"})
    return df


def build_pipeline(model) -> Pipeline:
    """Preprocessing + model in ONE object, so training and scoring prepare data identically."""
    numeric_steps = Pipeline([
        # Fill remaining gaps with the median (robust to outliers like 251 visits).
        ("impute", SimpleImputer(strategy="median")),
        # Rescale to mean 0, std 1 so big numbers (seconds) don't dominate small ones (pages).
        ("scale", StandardScaler()),
    ])
    categorical_steps = Pipeline([
        ("impute", SimpleImputer(strategy="constant", fill_value="Unknown")),
        # One 0/1 column per category. handle_unknown="ignore": an unseen source at
        # prediction time becomes all zeros instead of crashing the API.
        ("onehot", OneHotEncoder(handle_unknown="ignore")),
    ])
    preprocess = ColumnTransformer([
        ("num", numeric_steps, NUMERIC),
        ("cat", categorical_steps, CATEGORICAL),
    ])
    return Pipeline([("preprocess", preprocess), ("model", model)])


def evaluate(pipeline: Pipeline, X_test, y_test) -> dict:
    y_pred = pipeline.predict(X_test)               # hard 0/1 answer (threshold 0.5)
    y_prob = pipeline.predict_proba(X_test)[:, 1]   # probability of converting
    return {
        "accuracy": accuracy_score(y_test, y_pred),
        "precision": precision_score(y_test, y_pred),
        "recall": recall_score(y_test, y_pred),
        "f1": f1_score(y_test, y_pred),
        # ROC-AUC uses probabilities: it measures how well the model RANKS leads.
        "roc_auc": roc_auc_score(y_test, y_prob),
    }


def top_features(pipeline: Pipeline, n: int = 5) -> list[tuple[str, float]]:
    """Which inputs matter most to the chosen model."""
    names = pipeline.named_steps["preprocess"].get_feature_names_out()
    model = pipeline.named_steps["model"]
    if hasattr(model, "feature_importances_"):   # Random Forest: how much each feature reduces impurity
        values = model.feature_importances_
    else:                                        # Logistic Regression: size of each coefficient
        values = abs(model.coef_[0])
    ranked = sorted(zip(names, values), key=lambda pair: pair[1], reverse=True)
    return [(name, round(float(v), 4)) for name, v in ranked[:n]]


def main() -> None:
    df = load_and_clean(DATA_PATH)
    X = df[CATEGORICAL + NUMERIC]
    y = df[TARGET]

    # stratify=y keeps the same converted/not-converted ratio (~38/62) in train and test.
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, stratify=y, random_state=RANDOM_STATE
    )
    print(f"Train: {len(X_train)} leads | Test: {len(X_test)} leads | "
          f"Conversion rate: {y.mean():.1%}\n")

    candidates = {
        # max_iter raised so the solver has enough steps to converge.
        "LogisticRegression": LogisticRegression(max_iter=1000),
        # 200 trees vote; min_samples_leaf=5 stops trees memorising single leads (overfitting).
        "RandomForest": RandomForestClassifier(
            n_estimators=200, min_samples_leaf=5, random_state=RANDOM_STATE, n_jobs=-1
        ),
    }

    results, fitted = {}, {}
    for name, model in candidates.items():
        pipe = build_pipeline(model)
        pipe.fit(X_train, y_train)          # learns ONLY from training data
        results[name] = evaluate(pipe, X_test, y_test)  # judged on unseen test data
        fitted[name] = pipe

    # Comparison table
    table = pd.DataFrame(results).T.round(3)
    print("Model comparison (test set):")
    print(table.to_string(), "\n")

    # Pick by ROC-AUC: for lead scoring we care about ranking leads, not one fixed cut-off.
    best_name = max(results, key=lambda name: results[name]["roc_auc"])
    best = fitted[best_name]
    print(f"Best model: {best_name} (ROC-AUC {results[best_name]['roc_auc']:.3f})\n")

    feats = top_features(best)
    print("Top 5 features:")
    for name, value in feats:
        print(f"  {name:<50} {value}")

    joblib.dump(best, MODEL_PATH)
    METRICS_PATH.write_text(json.dumps({
        "dataset_rows": len(df),
        "train_rows": len(X_train),
        "test_rows": len(X_test),
        "features": CATEGORICAL + NUMERIC,
        "best_model": best_name,
        "models": {name: {k: round(v, 4) for k, v in m.items()} for name, m in results.items()},
        "top_features": feats,
    }, indent=2))
    print(f"\nSaved {MODEL_PATH.name} and {METRICS_PATH.name}")


if __name__ == "__main__":
    main()
