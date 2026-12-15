"""Training-to-registry pipeline for the academic-support risk model.

Stages: ingest -> validate -> train (tracked) -> evaluate -> quality gate
-> register (status Pending) -> export ONNX for edge serving.

Experiment tracking uses MLflow when it is installed; otherwise each run is
written as JSON under runs/ with the same fields (params, metrics, data hash).
"""
import argparse
import hashlib
import json
import os
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from generate_data import FEATURES

GATE_AUC = 0.80
SCHEMA = {
    "logins_7d": (0, 200),
    "missed_submissions": (0, 50),
    "avg_quiz": (0.0, 1.0),
    "attendance_rate": (0.0, 1.0),
    "forum_posts_30d": (0, 500),
    "days_since_last_login": (0, 365),
}


def validate(df: pd.DataFrame) -> None:
    """Gate 1: schema, nulls and ranges."""
    missing = [c for c in FEATURES + ["at_risk"] if c not in df.columns]
    assert not missing, f"missing columns: {missing}"
    assert not df[FEATURES].isnull().any().any(), "null values found"
    for col, (lo, hi) in SCHEMA.items():
        bad = ((df[col] < lo) | (df[col] > hi)).sum()
        assert bad == 0, f"{bad} out-of-range values in {col}"


def build(version: str):
    # Same algorithm for every version: versions differ by training data.
    return make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))


def track(run: dict) -> None:
    try:
        import mlflow  # optional

        with mlflow.start_run(run_name=run["model_version"]):
            mlflow.log_params(run["params"])
            mlflow.log_metrics(run["metrics"])
            mlflow.set_tag("data_sha256", run["data_sha256"])
    except ImportError:
        os.makedirs("runs", exist_ok=True)
        with open(f"runs/{run['run_id']}.json", "w") as f:
            json.dump(run, f, indent=2)


def export_onnx(model, path: str) -> bool:
    try:
        from skl2onnx import to_onnx

        onx = to_onnx(model, np.zeros((1, len(FEATURES)), dtype=np.float32),
                      options={"zipmap": False}, target_opset={"": 17, "ai.onnx.ml": 3})
        with open(path, "wb") as f:
            f.write(onx.SerializeToString())
        return True
    except Exception as e:  # converter coverage varies by model type
        print(f"  ONNX export skipped for {path}: {str(e)[:200]}")
        return False


def main(data_path: str, version: str, champion: str | None = None) -> dict:
    raw = open(data_path, "rb").read()
    data_sha = hashlib.sha256(raw).hexdigest()[:16]
    df = pd.read_csv(data_path)
    validate(df)

    X, y = df[FEATURES].astype("float32"), df["at_risk"]
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=0, stratify=y)

    model = build(version)
    t0 = time.perf_counter()
    model.fit(X_tr, y_tr)
    train_s = time.perf_counter() - t0

    proba = model.predict_proba(X_te)[:, 1]
    pred = (proba >= 0.5).astype(int)
    metrics = {
        "auc": round(float(roc_auc_score(y_te, proba)), 4),
        "accuracy": round(float(accuracy_score(y_te, pred)), 4),
        "f1": round(float(f1_score(y_te, pred)), 4),
        "train_seconds": round(train_s, 3),
    }
    model_version = f"risk-{version}"
    run = {
        "run_id": f"{model_version}-{data_sha}",
        "model_version": model_version,
        "params": {"algorithm": type(model).__name__, "test_size": 0.2, "seed": 0},
        "metrics": metrics,
        "data_sha256": data_sha,
        "rows": len(df),
    }
    track(run)

    # Gate 2: quality threshold, and no worse than the current champion
    # evaluated on the SAME new holdout data (champion/challenger check).
    if champion and os.path.exists(f"registry/{champion}/model.joblib"):
        champ = joblib.load(f"registry/{champion}/model.joblib")
        metrics["champion_auc_on_this_holdout"] = round(float(roc_auc_score(y_te, champ.predict_proba(X_te)[:, 1])), 4)
    passed = metrics["auc"] >= GATE_AUC and metrics["auc"] >= metrics.get("champion_auc_on_this_holdout", 0)
    status = "Pending" if passed else "Rejected"

    # Register: model artefact + model card. Approval (Gate 3) is manual.
    reg = f"registry/{model_version}"
    os.makedirs(reg, exist_ok=True)
    joblib.dump(model, f"{reg}/model.joblib")
    onnx_ok = export_onnx(model, f"{reg}/model.onnx")
    card = {
        "model_version": model_version,
        "status": status,
        "purpose": "Flag students who may need academic support; advisory only, never automated decisions.",
        "features": FEATURES,
        "metrics": metrics,
        "gate_auc": GATE_AUC,
        "data_sha256": data_sha,
        "onnx": onnx_ok,
        "limitations": "Trained on synthetic data; must be re-validated and fairness-tested on real, pseudonymised data.",
    }
    with open(f"{reg}/model_card.json", "w") as f:
        json.dump(card, f, indent=2)
    print(f"{model_version}: {metrics} -> {status}")
    return card


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/students.csv")
    ap.add_argument("--version", choices=["v1", "v2"], default="v1")
    ap.add_argument("--champion", default=None, help="current production model to beat")
    a = ap.parse_args()
    main(a.data, a.version, a.champion)
