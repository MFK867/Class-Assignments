"""Edge vs cloud inference timing, version comparison and a drift check.

Targets measured (same model, same 200 requests each):
  1. Edge device, in-process ONNX Runtime        (no network)
  2. Campus edge server, HTTP over local network  (FastAPI, no added delay)
  3. Cloud endpoint, HTTP through a WAN simulator (FastAPI behind a TCP proxy
     that adds a configurable one-way delay; default 20 ms each way, +/-5 ms
     jitter = ~40 ms round trip). This is a SIMULATION of a cloud region,
     not a live cloud deployment.
Also: outage test (proxy stopped), v1 vs v2 accuracy, PSI drift on shifted data.
"""
import asyncio
import json
import random
import statistics
import subprocess
import sys
import threading
import time

import httpx
import numpy as np
import onnxruntime as ort
import pandas as pd

from generate_data import FEATURES, generate

N = 200
API = "http://127.0.0.1:8000"
CLOUD = "http://127.0.0.1:8001"
HDR = {"x-api-key": "demo-key-change-me"}
ONE_WAY_MS, JITTER_MS = 20.0, 5.0


# ---------- WAN simulator: TCP proxy 8001 -> 8000 with delay ----------
async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            await asyncio.sleep((ONE_WAY_MS + random.uniform(-JITTER_MS, JITTER_MS)) / 1000)
            writer.write(data)
            await writer.drain()
    except Exception:
        pass
    finally:
        writer.close()


async def handle(cr, cw):
    sr, sw = await asyncio.open_connection("127.0.0.1", 8000)
    await asyncio.gather(pipe(cr, sw), pipe(sr, cw))


def run_proxy(stop: threading.Event):
    async def main():
        server = await asyncio.start_server(handle, "127.0.0.1", 8001)
        async with server:
            while not stop.is_set():
                await asyncio.sleep(0.05)
    asyncio.run(main())


def pct(xs, q):
    return float(np.percentile(xs, q))


def summarise(name, xs):
    return {"target": name, "n": len(xs), "p50_ms": round(pct(xs, 50), 3),
            "p95_ms": round(pct(xs, 95), 3), "mean_ms": round(statistics.mean(xs), 3)}


def psi(expected, actual, bins=10):
    edges = np.quantile(expected, np.linspace(0, 1, bins + 1))
    edges[0], edges[-1] = -np.inf, np.inf
    e = np.histogram(expected, edges)[0] / len(expected)
    a = np.histogram(actual, edges)[0] / len(actual)
    e, a = np.clip(e, 1e-6, None), np.clip(a, 1e-6, None)
    return float(np.sum((a - e) * np.log(a / e)))


def main():
    df = pd.read_csv("data/students.csv")
    sample = df.sample(N, random_state=1)
    payloads = [{"student_ref": r.student_ref, **{f: (int(r[f]) if f in ("logins_7d", "missed_submissions", "forum_posts_30d") else float(r[f])) for f in FEATURES}}
                for _, r in sample.iterrows()]

    # 1. Edge device: in-process ONNX Runtime
    sess = ort.InferenceSession("registry/risk-v2/model.onnx", providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0].name
    for p in payloads[:10]:  # warm-up
        sess.run(None, {inp: np.array([[p[f] for f in FEATURES]], dtype=np.float32)})
    edge = []
    for p in payloads:
        t0 = time.perf_counter()
        sess.run(None, {inp: np.array([[p[f] for f in FEATURES]], dtype=np.float32)})
        edge.append((time.perf_counter() - t0) * 1000)

    # Start API server and WAN proxy
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "serve:app", "--port", "8000", "--log-level", "warning"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    stop = threading.Event()
    th = threading.Thread(target=run_proxy, args=(stop,), daemon=True)
    th.start()
    for _ in range(50):
        try:
            if httpx.get(f"{API}/health").status_code == 200:
                break
        except Exception:
            time.sleep(0.2)

    def http_times(base):
        out = []
        with httpx.Client(headers=HDR, timeout=10) as c:
            for p in payloads[:10]:
                c.post(f"{base}/v1/risk/score", json=p)
            for p in payloads:
                t0 = time.perf_counter()
                r = c.post(f"{base}/v1/risk/score", json=p)
                out.append((time.perf_counter() - t0) * 1000)
                assert r.status_code == 200, r.text
        return out

    campus = http_times(API)
    cloud = http_times(CLOUD)

    # Sample request/response pairs for the report
    with httpx.Client(headers=HDR) as c:
        samples = [c.post(f"{API}/v1/risk/score", json=payloads[i]).json() for i in (0, 1)]
        samples_in = [payloads[0], payloads[1]]
        bad = c.post(f"{API}/v1/risk/score", json={**payloads[0], "avg_quiz": 1.7})
        noauth = httpx.post(f"{API}/v1/risk/score", json=payloads[0])
        models = c.get(f"{API}/v1/models").json()
        # batch throughput: all 20,000 students in one call
        allp = [{"student_ref": r.student_ref, **{f: (int(r[f]) if f in ("logins_7d", "missed_submissions", "forum_posts_30d") else float(r[f])) for f in FEATURES}}
                for _, r in df.iterrows()]
        t0 = time.perf_counter()
        br = c.post(f"{API}/v1/risk/batch", json={"students": allp}, timeout=120)
        batch_s = time.perf_counter() - t0
        high = sum(1 for x in br.json()["results"] if x["risk"] == "high")

    # Outage test: stop the WAN link
    stop.set()
    th.join(timeout=2)
    time.sleep(0.3)
    try:
        httpx.post(f"{CLOUD}/v1/risk/score", json=payloads[0], headers=HDR, timeout=2)
        cloud_offline = "answered"
    except Exception as e:
        cloud_offline = f"failed ({type(e).__name__})"
    sess.run(None, {inp: np.array([[payloads[0][f] for f in FEATURES]], dtype=np.float32)})
    edge_offline = "answered"
    srv.terminate()

    # Version comparison + drift
    cards = {v: json.load(open(f"registry/{v}/model_card.json")) for v in ("risk-v1", "risk-v2")}
    drifted = pd.read_csv("data/students_term2.csv")
    import joblib
    from sklearn.metrics import roc_auc_score
    drift_auc = {}  # whole term-2 dataset (v2 saw 80% of it in training; cards hold the clean holdout figures)
    for v in ("risk-v1", "risk-v2"):
        m = joblib.load(f"registry/{v}/model.joblib")
        drift_auc[v] = round(float(roc_auc_score(drifted.at_risk, m.predict_proba(drifted[FEATURES].astype("float32"))[:, 1])), 4)
    psis = {f: round(psi(df[f].values, drifted[f].values), 3) for f in FEATURES}

    results = {
        "timing": [summarise("Edge device (in-process ONNX Runtime)", edge),
                   summarise("Campus edge server (HTTP, local network)", campus),
                   summarise(f"Cloud endpoint (HTTP, simulated WAN ~{2*ONE_WAY_MS:.0f} ms RTT)", cloud)],
        "outage": {"cloud": cloud_offline, "edge": edge_offline},
        "samples": [{"request": samples_in[i], "response": samples[i]} for i in (0, 1)],
        "validation_error_status": bad.status_code,
        "no_auth_status": noauth.status_code,
        "models": models,
        "batch": {"students": len(allp), "seconds": round(batch_s, 2), "high_risk": high},
        "versions": {v: cards[v]["metrics"] | {"status": cards[v]["status"]} for v in cards},
        "drift": {"psi_term1_vs_term2": psis},
    }
    json.dump(results, open("results/benchmark_results.json", "w"), indent=2)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    import os
    os.makedirs("results", exist_ok=True)
    main()
