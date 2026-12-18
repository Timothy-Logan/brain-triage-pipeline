# Decision Log: Brain Triage Pipeline

Key architecture, data, model and operations decisions, with the trade-off and the commit that shows each one. SHAs are from `git log --oneline` on [Timothy-Logan/brain-triage-pipeline](https://github.com/Timothy-Logan/brain-triage-pipeline). Dates are commit dates (2026).

**Owner:** Timothy Logan (Team Lead) · **Team:** Timothy Logan, Justin Williams, Khalfani Norman

| # | Date | Decision | Reason / trade-off | Evidence | Commit |
|---|---|---|---|---|---|
| 1 | Nov 14 | FastAPI + SQLAlchemy + Alembic backend on PostgreSQL | typed request/response schemas and tracked, repeatable DB migrations | `backend/`, `8de8b8322297_initial_schema.py` | `c4ff7c3` |
| 2 | Nov 14 | Use Google Cloud Healthcare API (DICOM + HL7v2 stores) | standards-based ingest, so the pipeline could plug into a real PACS/RIS with configuration instead of rewrites; adds GCP lock-in | `backend/app/services/healthcare.py` | `c4ff7c3` |
| 3 | Nov 17 | Synthetic patients: wrap public JPGs as DICOM + HL7 orders | avoids all PHI/compliance risk in a course repo; trade-off: not real scanner output | `tools/seed.py` | `119ab04` |
| 4 | Nov 17 | Deploy on Cloud Run (serverless, scale to zero) instead of GKE/VMs | fits a 3-person team with no SRE and a near-zero budget; trade-off: ~20–50 s cold start | `backend/Dockerfile`, `backend/.gcloudignore` | `433b6f4` |
| 5 | Nov 17 | Rename `/healthz` to `/health` | Cloud Run reserves paths ending in `z` | `backend/app/routers/monitoring.py` | `433b6f4` |
| 6 | Nov 17 | Heartbeat + queue-backlog uptime checks with email alerts | cheapest useful ops signal: catches both "down" and "stuck" | `infra/monitoring/*.json` | `5fcc6ae` |
| 7 | Dec 6 | Separate model service from backend (3 services: backend, model, UI) | model needs 2 GiB for TensorFlow, backend 512 MiB; independent versioning, scaling and rollback | `model/app.py` | `4bfca71` |
| 8 | Dec 6 | Event-driven ingest via Pub/Sub push, with backend auto-inference and retries | studies processed seconds after upload, nothing runs while idle; idempotent ingest makes retries safe | `backend/app/services/pipeline.py` | `4bfca71` |
| 9 | Dec 6 | Persist full HL7 ORU^R01 text with each report | clinical interoperability output that can be inspected and audited | `4d56fecdd586_add_hl7_message_to_reports.py` | `4bfca71` |
| 10 | Dec 6 | Streamlit multipage radiologist UI | fastest path to a working worklist and demo; trade-off: not a production clinical UI (no SSO) | `Frontend/views/*.py` | `ec49330`, `77ae7fa` |
| 11 | Dec 6 | Record per-stage pipeline timing and demo ground truth | measure latency bottlenecks; keep true labels out of DICOM/HL7 so nothing can "cheat" | `c60a39e239a1_demo_cases_pipeline_timing.py` | `33d526d` |
| 12 | Dec 7 | Radiologist sign-off feedback loop (own read, agreement, sensitivity/specificity, confusion matrix) | human-in-the-loop governance; measures the model against radiologists after go-live | `a61270c8ea4a_radiologist_feedback.py`, `Frontend/views/model_stats.py` | `77e00b9` |
| 13 | Dec 9 | **Remove the heatmap explainability feature** | occlusion maps showed shortcut learning (skull outline/framing, not tumor); a misleading heatmap is worse than none. Documented in README section 7 | `README.md` | `97fae9c` |
| 14 | Dec 9 | Strict pipeline input check before inference | fail loudly on non-DICOM, non-MR, blank, multi-frame or undersized images instead of producing a silent wrong triage | `backend/app/services/validation.py`, `samples/bad_blank.dcm` | `8bedc08` |
| 15 | Dec 9 | Offline pytest suite (39 tests, in-memory DB, fake Healthcare API and model) | fast, repeatable tests that need no cloud access | `backend/tests/` | `ac1170d` |
| 16 | Dec 9 | Docker Compose local model + sample DICOMs per class | 3-command reproducible demo without a cloud account | `docker-compose.yml`, `samples/` | `87eb732` |
| 17 | Dec 9 | Load test against Cloud Run; SLO p95 ≤ 2,000 ms, errors ≤ 1 % | replace latency estimates with measurements. Result: SLO met up to 10 concurrent users, missed at 20 | `tools/loadtest.py`, `docs/loadtest/2026-12-09_*.md` | `dd03a95` |
| 18 | Dec 9 | One-command Cloud Run rollback script | recover from a bad release in about 5 s with no rebuild | `tools/rollback.sh` | `dd03a95`, `6e2a42b`, `3d17525` |
| 19 | Dec 17 | Final recommendation: Conditional Go (Go for academic/pilot demo; delay live clinical use) | missing clinical validation, subgroup audit, CI/CD and production sign-in | Final report, Phase 9 | — |

## Decisions considered and rejected

| Option | Why not |
|---|---|
| GKE / Kubernetes | cluster fee and ops overhead too high for a 3-person team |
| Cloud SQL | bills 24/7; an always-free e2-micro Postgres VM was used for the demo (Cloud SQL remains the production target) |
| GPU inference | unnecessary for MobileNetV2 at demo volume; CPU on Cloud Run is enough |
| Grad-CAM heatmap | 5 × 5 final feature map too coarse to be useful |

## Incident / change entries

Add new entries here (date, what happened, root cause, fix, commit), as described in [`runbook.md`](runbook.md) step 5.

| Date | Event | Root cause | Fix | Commit |
|---|---|---|---|---|
| Dec 9 | Rollback script failed on first `/health` call after switch | cold-start 429 while the revision scaled up; bash 3.2 incompatibility on macOS | retry `/health` through cold start; bash 3.2-compatible script | `6e2a42b`, `3d17525` |
