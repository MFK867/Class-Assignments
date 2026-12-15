"""Model-serving API for the academic-support risk model (FastAPI).

Endpoints
  GET  /health                 liveness check
  GET  /v1/models              registered versions and their status
  POST /v1/risk/score          score one student (online inference)
  POST /v1/risk/batch          score many students (batch inference)

Security in the prototype: an API key header stands in for university SSO;
pydantic validates every field and range; logs never contain feature values,
only the pseudonymous reference, model version and latency.
"""
import json
import logging
import os
import time
import uuid
from typing import List

import joblib
import numpy as np
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

FEATURES = ["logins_7d", "missed_submissions", "avg_quiz", "attendance_rate",
            "forum_posts_30d", "days_since_last_login"]
API_KEY = os.environ.get("RISK_API_KEY", "demo-key-change-me")
ACTIVE = os.environ.get("ACTIVE_MODEL", "risk-v2")  # rollback = set to risk-v1

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("risk-api")

MODELS = {}
for v in ("risk-v1", "risk-v2"):
    path = f"registry/{v}/model.joblib"
    card_path = f"registry/{v}/model_card.json"
    if os.path.exists(path) and json.load(open(card_path))["status"] == "Approved":
        MODELS[v] = joblib.load(path)  # only human-approved versions are served

app = FastAPI(title="Academic-support risk API", version="1.0")


class Student(BaseModel):
    student_ref: str = Field(pattern=r"^p-\d{5}$", description="pseudonymous key, never a real ID")
    logins_7d: int = Field(ge=0, le=200)
    missed_submissions: int = Field(ge=0, le=50)
    avg_quiz: float = Field(ge=0, le=1)
    attendance_rate: float = Field(ge=0, le=1)
    forum_posts_30d: int = Field(ge=0, le=500)
    days_since_last_login: float = Field(ge=0, le=365)


class Batch(BaseModel):
    students: List[Student] = Field(min_length=1, max_length=50000)


def level(p: float) -> str:
    return "high" if p >= 0.6 else "medium" if p >= 0.3 else "low"


def check_key(key: str | None) -> None:
    if key != API_KEY:
        raise HTTPException(status_code=401, detail="invalid or missing API key")


def get_model(version: str | None):
    v = version or ACTIVE
    if v not in MODELS:
        raise HTTPException(status_code=404, detail=f"model {v} not registered")
    return v, MODELS[v]


@app.get("/health")
def health():
    return {"status": "ok", "active_model": ACTIVE, "loaded": sorted(MODELS)}


@app.get("/v1/models")
def models():
    out = []
    for v in sorted(MODELS):
        with open(f"registry/{v}/model_card.json") as f:
            card = json.load(f)
        out.append({"model_version": v, "status": card["status"], "auc": card["metrics"]["auc"]})
    return {"active": ACTIVE, "models": out}


@app.post("/v1/risk/score")
def score(s: Student, x_api_key: str | None = Header(default=None), model_version: str | None = None):
    check_key(x_api_key)
    t0 = time.perf_counter()
    v, m = get_model(model_version)
    row = np.array([[getattr(s, f) for f in FEATURES]], dtype=np.float32)
    p = float(m.predict_proba(row)[0, 1])
    ms = (time.perf_counter() - t0) * 1000
    req = str(uuid.uuid4())[:8]
    log.info(json.dumps({"request_id": req, "ref": s.student_ref, "model": v, "ms": round(ms, 2)}))
    return {"request_id": req, "student_ref": s.student_ref, "risk": level(p),
            "score": round(p, 3), "model_version": v}


@app.post("/v1/risk/batch")
def batch(b: Batch, x_api_key: str | None = Header(default=None), model_version: str | None = None):
    check_key(x_api_key)
    v, m = get_model(model_version)
    X = np.array([[getattr(s, f) for f in FEATURES] for s in b.students], dtype=np.float32)
    ps = m.predict_proba(X)[:, 1]
    return {"model_version": v, "count": len(ps),
            "results": [{"student_ref": s.student_ref, "risk": level(float(p)), "score": round(float(p), 3)}
                        for s, p in zip(b.students, ps)]}
