# CCP prototype: academic-support risk model, training to serving, edge vs cloud

A small, fully local demonstration for the "Cloud for AI" CCP (Task 8). It covers
model inference through an API, a training-to-serving workflow with quality and
approval gates, model version comparison after drift, and edge-versus-cloud
inference timing. **All data is synthetic**; no cloud resources are used or billed.

## Run it

```bash
bash run_all.sh        # about 1 minute on a laptop CPU
```

| File | Role |
| --- | --- |
| `generate_data.py` | Synthetic student-activity data; `--term 2` adds data and concept drift |
| `train.py` | Validate (gate 1) → train → track → evaluate vs champion (gate 2) → register + ONNX export |
| `approve.py` | Human approval (gate 3); only Approved models are served |
| `serve.py` | FastAPI: `/health`, `/v1/models`, `/v1/risk/score`, `/v1/risk/batch` |
| `benchmark.py` | Edge vs campus vs simulated-cloud latency, outage test, drift (PSI) |
| `plot_results.py` | Charts in `results/` |
| `pipeline.yaml` | Pipeline definition (Kubeflow / SageMaker Pipelines style) |
| `Dockerfile` | Container image for the serving runtime |

## Setup used for the recorded results

- Linux container, Python 3, CPU only; scikit-learn logistic-regression pipeline, ONNX Runtime 1.x.
- 20,000 synthetic students per term; 80/20 stratified train/holdout split.
- 200 single-student requests per target after 10 warm-up requests.
- "Cloud endpoint" = the same FastAPI server reached through a local TCP proxy that adds
  20 ms ± 5 ms in each direction (≈40 ms round trip) to imitate a regional cloud. It is a
  simulation, not a measurement of a real provider.

## Recorded results

| Target | p50 (ms) | p95 (ms) |
| --- | --- | --- |
| Edge device, in-process ONNX Runtime | 0.007 | 0.008 |
| Campus edge server, HTTP over local network | 2.162 | 3.098 |
| Cloud endpoint, HTTP over simulated WAN | 46.494 | 66.489 |

| Model | Trained on | AUC, own holdout | AUC, term-2 holdout | Gate |
| --- | --- | --- | --- | --- |
| risk-v1 | Term-1 data | 0.830 | 0.828 | Passed, approved |
| risk-v2 | Term-2 data | 0.875 | 0.875 | Passed (≥ 0.80 and ≥ champion), approved |

- Batch endpoint scored all 20,000 students in 0.23 s; 788 flagged high risk.
- Validation: an out-of-range `avg_quiz` of 1.7 → HTTP 422; missing API key → HTTP 401.
- Outage test: with the WAN link stopped, the cloud call failed (ConnectError); the edge model still answered.
- Drift (PSI, term 1 vs term 2): logins_7d 2.241, missed_submissions 0.525, attendance_rate 0.398,
  days_since_last_login 0.215, avg_quiz 0.106, forum_posts_30d 0.001. PSI > 0.2 triggers retraining.

## Sample request and response

```http
POST /v1/risk/score
x-api-key: demo-key-change-me
{"student_ref":"p-11456","logins_7d":2,"missed_submissions":2,"avg_quiz":0.505,
 "attendance_rate":0.766,"forum_posts_30d":2,"days_since_last_login":3.7}

200 OK
{"request_id":"a254e8cf","student_ref":"p-11456","risk":"medium","score":0.544,"model_version":"risk-v2"}
```

Rollback: restart with `ACTIVE_MODEL=risk-v1`, or call with `?model_version=risk-v1`.

## Limitations

Synthetic data; single client on one machine; network delay is simulated; the edge timing
excludes the device's own UI and feature collection; results vary by hardware. Exact
timings differ slightly between runs. Real deployment requires fairness testing on
pseudonymised real data and instructor approval for any billable resources.
