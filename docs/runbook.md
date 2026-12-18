# Operations Runbook: Brain Triage Pipeline

**Service owner:** Timothy Logan (Team Lead) · **Team:** Timothy Logan, Justin Williams, Khalfani Norman
**GCP project:** `brain-mri-triage-dc26` · **Region:** `us-central1` · **Last updated:** 2026-12-17

> This is a course demo on synthetic data, with no 24/7 on-call. Alerts go to the team's email notification channel. In a clinical deployment this runbook would need a named on-call rotation and escalation to radiology operations.

## 1. Services at a glance

| Component | Resource | Health check |
|---|---|---|
| Backend (FastAPI) | Cloud Run `triage-backend` | `GET /health` (also runs `SELECT 1` on Postgres), `GET /health/queue` |
| Model (TensorFlow) | Cloud Run `triage-model` | `GET /health` (200 once the model is loaded; returns `model_version`) |
| UI (Streamlit) | Cloud Run `triage-ui` | loads in browser via `gcloud run services proxy` |
| Database | Compute Engine `triage-db` (e2-micro, PostgreSQL 15, private IP) | backend `/health` |
| Ingest | Healthcare API DICOM store → Pub/Sub `dicom-new-instance` → push to backend | queue check |
| Cleanup | Cloud Scheduler `purge-expired-images` (daily 03:00 Toronto) | Scheduler job status |

All services are private (IAM auth). Get a token with `TOKEN=$(gcloud auth print-identity-token)`.

## 2. Alerts

| Alert | Fires when | Definition |
|---|---|---|
| **Triage backend heartbeat down** | `/health` fails from 2+ regions for 5 min (checked every 5 min from Oregon, Iowa, Virginia) | `infra/monitoring/heartbeat-alert.json` |
| **Triage queue backed up** | `/health/queue` returns 503 for 5 min: more than 25 studies pending, or the oldest older than 30 min | `infra/monitoring/queue-alert.json` |
| **Billing budget** | spend reaches 50 / 90 / 100 % of CA$5 | billing budget `brain-mri-triage-budget` |

The in-app *Monitoring* page and the *Demo & internals* status lights show the same signals.

## 3. Incident procedure

### Step 1: Detect and acknowledge
Note the alert name and the time it fired. Open a short incident note (the decision log in step 5 is the permanent record).

### Step 2: Triage (find the failing layer)

```bash
# Backend health and queue
curl -s -H "Authorization: Bearer $TOKEN" https://triage-backend-1055320985255.us-central1.run.app/health
curl -s -H "Authorization: Bearer $TOKEN" https://triage-backend-1055320985255.us-central1.run.app/health/queue

# Model health (first call after idle can take 20–50 s: cold start)
curl -s -H "Authorization: Bearer $TOKEN" https://triage-model-1055320985255.us-central1.run.app/health

# Recent logs
gcloud run services logs read triage-backend --region us-central1 --limit 50
gcloud run services logs read triage-model   --region us-central1 --limit 50

# Database VM
gcloud compute instances describe triage-db --zone us-central1-a --format='value(status)'

# Which revision is serving
tools/rollback.sh triage-model --list
tools/rollback.sh triage-backend --list
```

Search backend logs for `PIPELINE CHECK FAILED` (input rejected by `validation.py`) versus model/HTTP errors (inference failure).

### Step 3: Mitigate

| Symptom | Likely cause | Action |
|---|---|---|
| Heartbeat down, VM status not `RUNNING` | Postgres VM stopped | `gcloud compute instances start triage-db --zone us-central1-a`, then re-check `/health` |
| Heartbeat down, VM running | bad backend revision or DB secret/connection issue | check logs; if it started after a deploy, roll back: `tools/rollback.sh triage-backend` |
| Queue backed up, model `/health` failing or slow | model down, crash-looping, or cold-start storm | `tools/rollback.sh triage-model` if a new revision is serving; otherwise wait for warm-up. Pub/Sub retries automatically (10 s → 10 min backoff, up to 1 day), and ingest is idempotent, so no studies are lost |
| Queue backed up, model healthy | ingest spike (above ~10 concurrent, p95 exceeds the 2 s SLO) | let autoscaling and retries drain it; temporarily raise model max instances if it persists |
| Many `PIPELINE CHECK FAILED` | bad or non-MR input being sent | not a system fault; fix the sender. Failed studies are kept off the worklist by design |
| Prediction quality concern (radiologist agreement drops, odd class mix) | model regression or data drift | roll back to the last known-good revision, then open a retraining review |
| Old study shows no image | 24 h temp copy purged | expected; backend re-fetches from the DICOM store |
| Budget alert | runaway instances or traffic | check Cloud Run instance counts; lower max instances |

### Step 4: Roll back (traffic switch, about 5 s, no rebuild)

```bash
tools/rollback.sh triage-model              # back to the previous revision
tools/rollback.sh triage-model <revision>   # to a specific revision
tools/rollback.sh triage-model --latest     # undo: back to the newest revision
```

The script waits for `/health` to return 200 and prints the serving `model_version`. Tested on 2026-12-09: `v1-1` → `00011-k5p` in 6 s and back in 5 s.

### Step 5: Recover and follow up

1. Confirm `/health` and `/health/queue` are 200 and the alert has auto-closed (30 min).
2. Confirm the queue drained (Monitoring page: pending count back to normal).
3. Add an entry to [`decision_log.md`](decision_log.md): what happened, root cause, fix, and the commit.
4. Add a regression test under `backend/tests/` that would have caught it, and run `python -m pytest` (39 offline tests).

## 4. Routine operations

| Task | How |
|---|---|
| Deploy a new model version | `gcloud run deploy triage-model ... --revision-suffix <tag>` (or `gcloud run services update triage-model --update-env-vars MODEL_VERSION=<v> --revision-suffix <tag>`). Requires owner sign-off, updated `model_card.md`, a fresh load test in `docs/loadtest/`, and a decision-log entry |
| Load test | `python3 tools/loadtest.py --url https://triage-model-1055320985255.us-central1.run.app --gcloud-auth` (results saved to `docs/loadtest/`) |
| Run tests | `cd backend && .venv/bin/python -m pytest -vv` |
| DB migration | `alembic upgrade head` through the DB tunnel (README, Developer guide) |
| Drift check (weekly) | compare the predicted-class distribution and radiologist agreement on *Model decisions & statistics*; open a retraining review if the class mix shifts more than 10 % |

## 5. Known gaps

- No 24/7 on-call or paging (email only)
- No automated CI/CD; deploys are manual
- No automated prediction-drift alert yet (weekly manual check)
- No Pub/Sub dead-letter topic yet
