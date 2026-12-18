# Brain MRI Triage Pipeline

AI-assisted triage for brain MRI, built on Google Cloud. MRI studies arrive through the **Google Cloud Healthcare API** (DICOM + HL7v2), a **MobileNetV2** classifier labels each scan as glioma, meningioma, pituitary tumor or no tumor, the backend turns that into an **urgency score** and **AI report**, sends an **HL7 ORU^R01** result, and places the study on a **radiologist worklist** sorted by urgency. Radiologists sign off with their own read, which is fed back to measure the model against human judgement.

> **Not a diagnostic device.** All AI output is a preliminary triage aid that requires radiologist review. All patient data in this project is synthetic.

Course project for INFT 41000 (Deploying Artificial Intelligence Systems), Durham College, Fall 2026.

---

## Quick start

### Run the model in a container (3 commands)

Needs Docker. Runs the trained MobileNetV2 model locally on port 8090; no cloud account needed.

```bash
git clone https://github.com/Timothy-Logan/brain-triage-pipeline.git && cd brain-triage-pipeline
docker compose up --build -d
curl -X POST -H "Content-Type: application/dicom" --data-binary @samples/meningioma.dcm http://localhost:8090/predict
```

Expected response:

```json
{"predicted_class": "meningioma", "probabilities": {"glioma": 0.0, "meningioma": 0.9999, "notumor": 0.0, "pituitary": 0.0}, "confidence": 0.9999, "model_version": "mobilenetv2-v1"}
```

The first build takes a few minutes (TensorFlow download). `samples/` holds one synthetic test DICOM per class (`glioma.dcm`, `meningioma.dcm`, `pituitary.dcm`, `notumor.dcm`) plus `bad_blank.dcm` for the input check. Stop with `docker compose down`.

### Run the tests

```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -vv
```

39 tests, fully offline (in-memory database, fake Google Healthcare API and model), under 1 second. They cover urgency scoring, the AI report and HL7 ORU message, the pipeline input check, the end-to-end pipeline, and the radiologist worklist rules. To see a test catch a mistake, change glioma's weight in `backend/app/services/urgency.py` from `100.0` to `10.0` and run them again: three tests fail.

### Pipeline input check

Every image is checked before it reaches the model (`backend/app/services/validation.py`). An image fails if it is not a readable DICOM, is not an MRI (modality MR), has no pixel data, is a multi-frame series, is smaller than 64 px or larger than 4096 px a side, or is blank. A failed image is marked `failed` with the reason, logged as `PIPELINE CHECK FAILED`, never scored, never put on the worklist, and shown as a critical alert in the UI. Try it:

- **UI:** *Demo & internals → Send bad input* (blank image, CT instead of MRI, or a 16 x 16 thumbnail), then open *Live tasks* or *Monitoring*
- **API:** `curl -X POST --data-binary @samples/bad_blank.dcm -H "Authorization: Bearer $(gcloud auth print-identity-token)" https://triage-backend-1055320985255.us-central1.run.app/demo/validate` returns `422` with `"problems": ["image is blank or uniform (no usable contrast)"]`

### Load test and live monitoring signal

```bash
python3 tools/loadtest.py --url https://triage-model-1055320985255.us-central1.run.app --gcloud-auth   # deployed model
python3 tools/loadtest.py --url http://localhost:8090                                                   # local container
```

Sends the sample DICOMs to `/predict` at 1, 5, 10 and 20 concurrent users (20 s each) and prints a table of p50/p95 latency, error rate, throughput and whether each level meets the SLO (set with `--slo-p95-ms` and `--slo-error-rate`). Results are saved in [`docs/loadtest/`](docs/loadtest/). While it runs, the *triage-model* service's **Metrics** tab in the Cloud Run console shows request count, p95 latency and instance count live.

First run (2026-12-09, deployed model, 1 instance, placeholder SLO p95 ≤ 2 s and ≤ 1 % errors):

| Concurrent users | Requests | p50 latency | p95 latency | Error rate | Throughput (req/s) | Meets SLO? |
|---|---|---|---|---|---|---|
| 1 | 56 | 367 ms | 413 ms | 0.0 % | 2.7 | yes |
| 5 | 121 | 830 ms | 1031 ms | 0.0 % | 5.8 | yes |
| 10 | 127 | 1670 ms | 1873 ms | 0.0 % | 5.9 | yes |
| 20 | 156 | 2898 ms | 2997 ms | 0.0 % | 6.9 | no |

### Versioning and rollback

Every deploy is an immutable Cloud Run **revision**, and every prediction carries a `model_version` (also returned by `/health`). Rolling back is a traffic switch, with no rebuild:

```bash
tools/rollback.sh triage-model --list      # revisions, * = serving
tools/rollback.sh triage-model             # roll back to the previous revision (~5 s)
tools/rollback.sh triage-model --latest    # undo: back to the newest revision
```

Releasing a new version: `gcloud run services update triage-model --region us-central1 --update-env-vars MODEL_VERSION=<version> --revision-suffix <tag>` (config only), or `gcloud run deploy ... --revision-suffix <tag>` for a new image. Tested 2026-12-09: `v1-1` (mobilenetv2-v1.1) → `00011-k5p` (mobilenetv2-v1) in 6 s, and back in 5 s. The first request after a switch can take ~20-50 s if that revision has scaled to zero (cold start).

---

## Table of contents

1. [The problem](#1-the-problem)
2. [What the system does](#2-what-the-system-does)
3. [Architecture](#3-architecture)
4. [Cloud components](#4-cloud-components)
5. [Dataset](#5-dataset)
6. [The model](#6-the-model)
7. [Explainability: tested and removed](#7-explainability-tested-and-removed)
8. [Urgency scoring](#8-urgency-scoring)
9. [AI-use log](#9-ai-use-log)
10. [AI report and HL7 messaging](#10-ai-report-and-hl7-messaging)
11. [Radiologist workflow and feedback loop](#11-radiologist-workflow-and-feedback-loop)
12. [User interface](#12-user-interface)
13. [Running the class demo](#13-running-the-class-demo)
14. [Database](#14-database)
15. [API reference](#15-api-reference)
16. [Monitoring and operations](#16-monitoring-and-operations)
17. [Security and privacy](#17-security-and-privacy)
18. [Cost](#18-cost)
19. [Results](#19-results)
20. [Limitations and ethics](#20-limitations-and-ethics)
21. [Challenges and lessons learned](#21-challenges-and-lessons-learned)
22. [Future work](#22-future-work)
23. [Developer guide](#23-developer-guide)
24. [Repository layout](#24-repository-layout)

---

## 1. The problem

Radiology departments read studies roughly in the order they arrive. A scan showing an aggressive tumor can sit in the queue behind dozens of routine studies. This project asks: **can an AI model look at each brain MRI as soon as it arrives and push the most urgent ones to the top of the radiologist's queue?**

The goal is **prioritization, not diagnosis**. The radiologist still reads every study; the AI only changes the order and gives them a head start with a preliminary report.

## 2. What the system does

1. A brain MRI and its imaging order arrive from the "hospital" (simulated by our demo sender) in standard healthcare formats: **DICOM** for the image, **HL7 v2** for the order.
2. The Google Healthcare API stores them and publishes a notification.
3. The backend picks up the new image, stores a temporary copy, and sends it to the model.
4. The model returns probabilities for four classes: glioma, meningioma, pituitary tumor, no tumor.
5. The backend converts those into an **urgency score (0-100)** and level (critical / high / medium / low), writes a preliminary **AI report**, and sends an **HL7 ORU^R01 result message** back to the Healthcare API.
6. The study lands on the **radiologist worklist**, highest urgency first.
7. A radiologist claims the study, reviews the image and the AI's per-class scores, records their own read, and signs off.
8. The radiologist's read is compared with the model's, producing live **agreement, sensitivity, specificity and a confusion matrix**.

Everything runs serverless on Google Cloud and costs close to nothing at demo volume.

## 3. Architecture

```
                         ┌──────────────────────── Google Cloud Healthcare API ────────────────────────┐
 Demo sender             │                                                                             │
 (UI button or           │   HL7v2 store  ◀── ORM^O01 order          ORU^R01 result ──▶  HL7v2 store   │
  tools/seed.py)         │                                                                             │
   JPG → DICOM ─────────▶│   DICOM store ──▶ Pub/Sub topic "dicom-new-instance"                         │
   + HL7 order           └──────────────────────────────┬──────────────────────────────────────────────┘
                                                        │ push (authenticated)
                                                        ▼
                    ┌────────────────────── Cloud Run: triage-backend (FastAPI) ──────────────────────┐
                    │ 1. fetch image + metadata (DICOMweb)      4. urgency score + AI report           │
                    │ 2. save temp copy to Postgres             5. send HL7 ORU result                 │
                    │ 3. call model ───────────────┐            6. add to radiologist worklist         │
                    └──────────────┬───────────────┼──────────────────────────────▲───────────────────┘
                                   │ private VPC    │ authenticated HTTPS          │ REST API
                                   ▼                ▼                              │
                     PostgreSQL 15 on       Cloud Run: triage-model         Cloud Run: triage-ui
                     e2-micro VM            (TensorFlow MobileNetV2,        (Streamlit: worklist,
                     (studies, results,      /predict)                       monitoring, stats, demo)
                      worklist, sign-offs)

 Cloud Scheduler ──▶ daily image purge      Cloud Monitoring ──▶ uptime checks + email alerts
```

### Step-by-step data flow

| # | Step | Where | Format |
|---|---|---|---|
| 1 | Imaging order is created | Demo sender → HL7v2 store | HL7 v2.5 ORM^O01 |
| 2 | Image is uploaded | Demo sender → DICOM store (STOW-RS) | DICOM Secondary Capture, MR |
| 3 | Store publishes "new instance" event | DICOM store → Pub/Sub | instance path |
| 4 | Pub/Sub pushes event to backend | Pub/Sub → `POST /pubsub/dicom` | JSON envelope, OIDC-authenticated |
| 5 | Backend fetches image + header | DICOMweb WADO-RS | DICOM / DICOM JSON |
| 6 | Temp copy + metadata saved | Postgres `studies` | 24 h image TTL |
| 7 | Inference | backend → `triage-model /predict` | DICOM bytes in, JSON out |
| 8 | Urgency score, report, ORU | backend | HL7 v2.5 ORU^R01 → HL7v2 store |
| 9 | Worklist entry created | Postgres `worklist` | sorted by urgency |
| 10 | Radiologist review + sign-off | UI → backend | radiologist label stored |

If step 7 fails (for example the model is cold-starting), the backend returns HTTP 500 and **Pub/Sub automatically retries** with backoff (10 s up to 10 min). Ingest is idempotent, so a retry never creates duplicates.

### Design decisions

- **Event-driven, not polling.** Pub/Sub push means a study is processed seconds after upload and nothing runs while idle.
- **Three separate services** (backend, model, UI) so each scales and deploys on its own. The model needs 2 GiB for TensorFlow; the backend needs 512 MiB.
- **Standards-based.** Real hospital systems speak DICOM and HL7; using the Google Healthcare API means the pipeline would plug into a real PACS/RIS with configuration, not rewrites.
- **Temporary image store.** The DICOM store is the permanent copy. Postgres only holds a 24-hour working copy; if it has been purged the backend transparently re-fetches it.
- **Serverless + scale to zero** to stay inside the free tier.

## 4. Cloud components

All resources live in GCP project `brain-mri-triage-dc26`, region `us-central1`.

| Component | Resource | Configuration |
|---|---|---|
| Healthcare dataset | `brain-mri-dataset` | holds both stores |
| DICOM store | `brain-mri-dicom` | publishes to Pub/Sub `dicom-new-instance` |
| HL7v2 store | `brain-mri-hl7v2` | receives ORM orders and ORU results |
| Event bus | Pub/Sub `dicom-new-instance` → subscription `dicom-new-instance-push` | push to backend, ack deadline 300 s, retry 10-600 s, 1-day retention |
| Backend | Cloud Run `triage-backend` | FastAPI, 512 MiB, 0-2 instances, Direct VPC egress to the DB |
| Model | Cloud Run `triage-model` | TensorFlow CPU, 2 GiB, startup CPU boost, 0-1 instance |
| UI | Cloud Run `triage-ui` | Streamlit, 1 GiB, 0-1 instance, session affinity |
| Database | Compute Engine `triage-db` | e2-micro (always free), Debian 12, PostgreSQL 15, private IP only |
| Secrets | Secret Manager `database-url` | DB connection string |
| Images | Artifact Registry `triage-images`, `cloud-run-source-deploy` | container images |
| Scheduler | Cloud Scheduler `purge-expired-images` | daily 03:00 America/Toronto |
| Monitoring | 2 uptime checks, 2 alert policies, email channel | see section 16 |
| Budget | Billing budget `brain-mri-triage-budget` | CA$5, alerts at 50 / 90 / 100 % |

Service URLs (all private; see section 23 for access):

- Backend: `https://triage-backend-1055320985255.us-central1.run.app`
- Model: `https://triage-model-1055320985255.us-central1.run.app`
- UI: `https://triage-ui-1055320985255.us-central1.run.app`

## 5. Dataset

[Brain Tumor MRI Dataset](https://www.kaggle.com/datasets/masoudnickparvar/brain-tumor-mri-dataset) (Masoud Nickparvar, Kaggle).

| Split | Images | Used for |
|---|---|---|
| Training | 5,600 (80 % train = 4,480, 20 % validation = 1,120) | model training |
| Testing | 1,600 | final model evaluation **and** every image sent through the pipeline |

Four classes: glioma, meningioma, pituitary, no tumor. Images are JPGs of single 2D slices in mixed orientations (axial, sagittal, coronal).

**Converting to DICOM.** The dataset is JPG, but real scanners produce DICOM, so the demo sender wraps each JPG as a DICOM Secondary Capture (8-bit grayscale, modality MR) with a **synthetic patient** (random name, ID, birth date, sex), accession number and study/series/instance UIDs, plus a matching HL7 order.

**No data leakage.** Only *Testing* images are sent through the pipeline, so the model never sees an image it was trained on. The true label is stored only in a separate `demo_cases` table (or `data/manifest.csv` for the CLI tool); it is never written into the DICOM or HL7, so nothing in the pipeline can "cheat".

## 6. The model

Training notebook: [`Notebook/finalproject_INFT410000.ipynb`](Notebook/finalproject_INFT410000.ipynb) (Google Colab, TensorFlow/Keras). Trained weights: [`model/brain_tumor_mobilenetv2_model.keras`](model/brain_tumor_mobilenetv2_model.keras) (24 MB).

### Architecture

- **Base:** MobileNetV2 pre-trained on ImageNet (transfer learning), input 150 × 150 × 3
- **Augmentation** (training only): random horizontal/vertical flip, rotation ±15 %, zoom ±15 %
- **Head:** global average pooling → dropout 0.4 → dense softmax (4 classes)
- **Preprocessing** is built into the model (`mobilenet_v2.preprocess_input`), so it takes raw 0-255 pixels

MobileNetV2 was chosen because it is small and fast enough to run on CPU in a serverless container, with no GPU cost.

### Training (two stages)

| Stage | What trains | Epochs | Learning rate | Result |
|---|---|---|---|---|
| 1. Feature extraction | classifier head only, base frozen | 10 | 1e-3 | ~78-82 % validation accuracy |
| 2. Fine-tuning | last 50 layers of MobileNetV2 + head | 15 (epochs 11-25) | 5e-5 | 94.4 % validation accuracy |

Optimizer Adam, loss sparse categorical cross-entropy, batch size 32.

### Evaluation

| Metric | Value |
|---|---|
| **Test accuracy (1,600 held-out images)** | **91.2 %** |
| Test loss | 0.485 |
| Final validation accuracy | 94.4 % |

The most common confusion is **glioma ↔ meningioma**, which matches what is known about this dataset: both are tumors that can look similar on a single 2D slice.

### Model service (`model/app.py`)

| Endpoint | Input | Output |
|---|---|---|
| `POST /predict` | raw DICOM bytes | `{predicted_class, probabilities, confidence, model_version}` |
| `GET /health` | | 200 once the model is loaded |

Inference preprocessing exactly matches training: DICOM pixels → RGB → bilinear resize to 150 × 150 → raw 0-255. The model is loaded once at startup and warmed up with a dummy prediction. Class order (`glioma, meningioma, notumor, pituitary`) matches the alphabetical folder order Keras used during training.

## 7. Explainability: tested and removed

We built and tested an **AI heatmap** to show which parts of each scan drove the model's prediction, then removed it from the final system.

- **Grad-CAM** (the standard method) was too coarse: at a 150 × 150 input, MobileNetV2's last layer is only a 5 × 5 grid, and earlier, sharper layers gave noise
- **Occlusion sensitivity** (hide one patch at a time and measure how much the model's score drops) gave clean maps, but on many scans the important regions were the **skull outline and image edges, not the tumor**. Filling hidden patches with a blurred copy of the image instead of flat grey (to rule out our own method as the cause) gave the same result

**Finding: shortcut learning.** The Kaggle dataset was assembled from several sources, and each tumor class mostly comes from different hospitals and scanners. The model appears to rely partly on source-specific cues (head framing, skull outline, contrast) rather than only on the tumor. Its 91 % test accuracy therefore likely **overstates** how it would perform on scans from a new hospital.

A heatmap that often points away from the tumor would mislead radiologists, so the feature was removed. The finding is a key reason the system keeps every study under radiologist review and measures the model against radiologist sign-offs (section 11). Fixes are listed in section 22.

## 8. Urgency scoring

Code: [`backend/app/services/urgency.py`](backend/app/services/urgency.py)

```
score = Σ (class weight × class probability)
      + 15 if the model's top confidence < 0.60   (uncertain cases get human eyes sooner)
      capped at 100
```

| Class | Weight | Rationale |
|---|---|---|
| Glioma | 100 | often malignant and fast-growing |
| Meningioma | 60 | usually benign but can cause mass effect |
| Pituitary tumor | 50 | usually benign, can affect vision/hormones |
| No tumor | 5 | routine |

| Score | Level | Worklist priority shown in UI |
|---|---|---|
| ≥ 75 | critical | STAT |
| 50-74 | high | Urgent |
| 25-49 | medium | Routine |
| < 25 | low | Routine |

Example: probabilities glioma 0.10, meningioma 0.78, pituitary 0.07, no tumor 0.05 → 10 + 46.8 + 3.5 + 0.25 = **60.6, high (Urgent)**.

Using probabilities instead of only the top label means a scan that is 40 % glioma still ranks above one that is 99 % no tumor.

## 9. AI-use log

Record of how AI assistants were used in this project, as required for INFT 41000. AI output was treated as a draft: every number, file name and commit SHA was checked against the repository before it was submitted, and the team is responsible for all submitted work.

**What the product's own AI is** is covered elsewhere (the MobileNetV2 classifier, sections 6–8). This log covers AI tools used to *build and document* the project.

| Date | Tool | Who | What it was used for | How it was checked |
|---|---|---|---|---|
| 2026-12-17 | Claude (Anthropic) | Khalfani Norman | Filled the final report's Phase 7 load-test table and Phase 10 commit SHAs from `docs/loadtest/` and `git log` | every value compared against `docs/loadtest/2026-12-09_*.md` and `git log --oneline` |
| 2026-12-17 | Claude (Anthropic) | Khalfani Norman | Reviewed the final report against the repo and flagged mismatches (SLO 2,000 ms vs 3,000 ms, the removed heatmap still listed as a to-do, security and Pub/Sub statements, commit authorship wording) | each flagged item confirmed in `tools/loadtest.py`, README sections 7 and 17, and `git log` |
| 2026-12-17 | Claude (Anthropic) | Khalfani Norman | Drafted `docs/model_card.md`, `docs/runbook.md`, `docs/decision_log.md` and this section, from the README, code and commit history | content cross-checked against README sections 4–8 and 16–22, `infra/monitoring/*.json`, `tools/rollback.sh`; reviewed by the team before commit |
| 2026-11-14 to 2026-12-09 | Not recorded | Timothy Logan | Backend, pipeline, Healthcare API and Pub/Sub ingest, model service, Cloud Run deployment, tests, load test and rollback tooling (17 commits) | AI use during this work was not logged at the time and could not be recalled for this log |
| 2026-12-05 to 2026-12-06 | Not recorded | Justin Williams | Training notebook (`Notebook/finalproject_INFT410000.ipynb`), trained model file, Streamlit frontend (`Frontend/`) (4 commits) | AI use during this work was not logged at the time and could not be recalled for this log |

**Gap noted:** this log was started at the end of the project, so AI use during the build (Nov 14 – Dec 9) wasn't recorded as it happened. For future work the team will add entries when a tool is used, not afterwards.

**Policy we followed**

- No real patient data, credentials or secrets were ever given to an AI tool.
- AI-generated text or code was reviewed by a team member before being committed or submitted.
- Facts (metrics, SHAs, file paths) come from the repository, not from the AI.


## 10. AI report and HL7 messaging

Code: [`backend/app/services/report.py`](backend/app/services/report.py)

**AI report** (stored in `reports`, shown in the UI):

- *Findings:* model version, probability for every class, model confidence
- *Impression:* e.g. "Findings suggestive of Meningioma. Urgency: high (60.6/100)." plus a low-confidence note when relevant and the disclaimer "AI-generated preliminary assessment for triage only. Not a diagnosis. Requires radiologist review."

**HL7 v2.5 messages** (both stored in the Google HL7v2 store):

Incoming order, sent with every image:
```
MSH|^~\&|DEMO|CLASSROOM|BRAIN-TRIAGE|AI|20261206174331||ORM^O01|...|P|2.5
PID|1||DEMO-84EBC1A5||MARTIN^RILEY||19670412|F
ORC|NW|A1B2C3D4E5F6|||SC||||20261206174331
OBR|1|A1B2C3D4E5F6|DEMO84EBC1A5|MRBRAIN^MRI Brain|||20261206174331
ZDS|1.2.826.0.1...^BRAIN-TRIAGE^Application^DICOM
```

Outgoing AI result, sent after inference:
```
MSH|^~\&|BRAIN-TRIAGE|AI|RIS|HOSPITAL|20261206174335||ORU^R01|...|P|2.5
PID|1||DEMO-84EBC1A5||MARTIN^RILEY
OBR|1||DEMO84EBC1A5|BRAINMRI^Brain MRI AI Triage|||20261206174335|...|F
ZDS|1.2.826.0.1...^BRAIN-TRIAGE^Application^DICOM
OBX|1|TX|FINDINGS^AI Findings||Model: mobilenetv2-v1\.br\Class probabilities: ...||||||F
OBX|2|TX|IMPRESSION^AI Impression||Findings suggestive of Meningioma. Urgency: high ...||||||F
OBX|3|NM|URGENCY^Urgency Score||60.6|score|0-100|||F
OBX|4|ST|URGENCYLVL^Urgency Level||high||||||F
```

The **accession number** links the order, the image and the result; the **ZDS** segment carries the DICOM Study Instance UID (a common convention for linking HL7 to imaging). Free text is escaped per HL7 rules (`\F\`, `\S\`, `\.br\` for line breaks). A failed ORU send is logged but never blocks the worklist.

## 11. Radiologist workflow and feedback loop

The worklist (`/worklist`) is sorted by urgency score, then wait time. Each item moves through:

```
pending ──claim──▶ in_review ──complete (sign-off)──▶ completed
            ◀──release──
```

**Sign-off form.** Clicking *Complete* opens a form where the radiologist picks **their own read** (glioma / meningioma / pituitary / no tumor, pre-filled with the AI's answer) and optional notes. The backend stores `radiologist_label`, `radiologist_notes`, `signed_off_by`, `signed_off_at` and `radiologist_agrees` (whether the read matches the model).

**Feedback loop.** Signed-off reads are treated as ground truth on the *Model decisions & statistics* page:

| Metric | Meaning |
|---|---|
| Agreement with radiologists | % of signed-off studies where the radiologist's read matched the AI |
| Confirmed | AI said X and the radiologist agreed |
| Sensitivity (per class) | of studies the radiologist called X, how many the AI also called X |
| Specificity (per class) | of studies the radiologist did **not** call X, how many the AI also did not |
| PPV (per class) | when the AI said X, how often it was right |
| Confusion matrix | AI prediction (rows) vs radiologist read (columns); diagonal = agreement |

In a real deployment this is how a hospital would monitor a model after go-live: performance against its own radiologists on its own patients, which can drift from the original test set.

## 12. User interface

Streamlit app ([`Frontend/`](Frontend/)), five pages in the sidebar. All data comes from the backend API through [`Frontend/data.py`](Frontend/data.py).

| Page | What it shows |
|---|---|
| **Monitoring** | Active alerts (failed studies, low-confidence results, unclaimed urgent items), KPIs (in progress, failed, average time to worklist), system health for API, ingest, inference, image store and worklist |
| **Live tasks** | Every study moving through the pipeline with a 5-stage progress bar (DICOM notification → Image ready → Inference → HL7 report built → On worklist). Auto-refreshes every 5 s, searchable |
| **Task detail** (click any study) | The MRI, timeline with timestamps per stage, model decision with per-class scores, the full HL7 ORU, buttons to re-run inference, download HL7 and open the worklist |
| **Model decisions & statistics** | Decision breakdown, studies per day, agreement with radiologists, per-class sensitivity/specificity/PPV, AI-vs-radiologist confusion matrix, recent decisions with the radiologist's read |
| **Radiologist worklist** | Queue with priority badge (STAT / Urgent / Routine), AI result, wait time; claim, release, and sign off with your own read |
| **Demo & internals** | Class-demo controls and a look inside every component (see below) |

### Demo & internals page

Clearly labelled as a demo-only view; a real clinical system would never expose internals like this.

- **Run a demo:** pick a tumor type (or random) and 1-10 studies, click *Send*. *Wake model* warms up the model before presenting. *Reset demo* clears all studies, results and worklist (the Google stores are untouched)
- **Scoreboard:** every demo study with true label vs model prediction, ✓/✗, and **live accuracy**, refreshing every 4 s
- **Live architecture:** diagram of every component with a green/red status light and response time (Postgres, DICOM store, HL7v2 store, Pub/Sub backlog, model)
- **Pipeline timing (last 24 h):** notification → ingest, model inference time, ingest → worklist, end to end
- **Database:** row counts and the latest 5 rows of every table (image bytes hidden)
- **Study inspector:** the raw DICOM header (every tag) and the HL7 order and result side by side for any study

## 13. Running the class demo

**Before class (5 minutes ahead)**

1. Open the UI (section 23: `gcloud run services proxy triage-ui --region us-central1 --port 8501`, then http://localhost:8501)
2. **Demo & internals → Wake model.** Services scale to zero when idle; the first model call after a while takes ~40 s
3. **Reset demo** for a clean slate (also resets timing averages)

**Suggested script**

1. **Demo & internals:** walk through the live architecture diagram (all green)
2. **Send** 5 random studies. Watch the scoreboard fill in within ~10-20 s and the live accuracy update
3. **Live tasks:** show studies moving through the five stages
4. **Radiologist worklist:** point out the STAT/Urgent studies at the top. Claim one
5. **Task detail:** show the scan, the model's per-class scores, and the HL7 result
6. **Sign off** with your read (try disagreeing with the AI once)
7. **Model decisions & statistics:** agreement, sensitivity/specificity and the confusion matrix update
8. **Demo & internals → Study inspector:** the raw DICOM tags and the HL7 order → result pair
9. If the model gets one wrong (glioma vs meningioma is the usual one), use it: this is exactly why the radiologist review and feedback loop exist

## 14. Database

PostgreSQL 15 on the `triage-db` VM, schema managed with Alembic ([`backend/migrations/`](backend/migrations/)).

| Table | Purpose | Key columns |
|---|---|---|
| `studies` | one row per DICOM instance | UIDs, accession, patient ID/name, modality, status (`received → processing → inferred → reported`, or `failed`), error, temp `image_data` + `expires_at`, `notified_at`, `received_at` |
| `inferences` | model output | model version, predicted class, probabilities (JSONB), confidence, `latency_ms` |
| `reports` | AI report + sign-off | urgency score/level, findings, impression, HL7 message name + full ORU text, radiologist label/notes/agrees, signed off by/at |
| `worklist` | radiologist queue | urgency score, status (`pending / in_review / completed`), assigned radiologist; index on (status, urgency desc) |
| `demo_cases` | demo ground truth | accession, true label, source file, sent at |

`inferences`, `reports` and `worklist` reference `studies` with cascading deletes. Images are purged from Postgres after 24 h by a daily job; metadata, results and sign-offs are kept.

## 15. API reference

Backend: FastAPI. Interactive docs at `/docs` (via `gcloud run services proxy triage-backend --region us-central1`, then http://localhost:8080/docs). Every request needs a Google identity token.

**Ingest**

| Method | Path | Purpose |
|---|---|---|
| POST | `/pubsub/dicom` | Pub/Sub push target: ingest the instance, then run inference |

**Studies**

| Method | Path | Purpose |
|---|---|---|
| GET | `/studies?status=` | studies (newest first) with inference and report |
| GET | `/studies/{id}` | one study with inference and report |
| GET | `/studies/{id}/image` | DICOM bytes (re-fetched from the DICOM store if purged) |
| POST | `/studies/{id}/infer` | run or re-run the model on a study |
| POST | `/studies/infer-pending` | process the backlog of studies waiting for a result |
| POST | `/studies/{id}/inference` | manually post a model result (testing / external models) |
| POST | `/studies/purge` | clear expired temp images (called daily by Cloud Scheduler) |

**Worklist**

| Method | Path | Body |
|---|---|---|
| GET | `/worklist?status=` | highest urgency first |
| POST | `/worklist/{id}/claim` | `{"radiologist": "dr.smith"}` |
| POST | `/worklist/{id}/release` | `{"radiologist": "dr.smith"}` |
| POST | `/worklist/{id}/complete` | `{"radiologist": "dr.smith", "label": "meningioma", "notes": "..."}` |

**Health and demo**

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | heartbeat (checks the DB) |
| GET | `/health/queue` | 200 OK, or 503 if more than 25 images are waiting or the oldest has waited over 30 min |
| GET | `/demo/classes` | demo images available per class |
| POST | `/demo/send` | `{"label": "random", "count": 3}` |
| GET | `/demo/results` | demo scoreboard and accuracy |
| POST | `/demo/reset` | clear studies, results, worklist, demo labels |
| GET | `/demo/system` | component status, queue, timings, DB snapshot |
| GET | `/demo/studies/{id}/dicom-tags` | DICOM header |
| GET | `/demo/studies/{id}/hl7` | HL7 order and result for a study |

## 16. Monitoring and operations

| What | How | Alert |
|---|---|---|
| **Heartbeat** | Cloud Monitoring uptime check on `/health` every 5 min from Oregon, Iowa and Virginia (authenticated with an OIDC token). `/health` runs `SELECT 1` against Postgres, so it catches both the API and the database being down | email if failing from 2+ regions for 5 min |
| **Queue backlog** | Uptime check on `/health/queue`, which returns 503 when images pile up waiting for the model (> 25 pending, or oldest > 30 min) | email if failing for 5 min |
| **Pub/Sub retries** | failed deliveries retry automatically with 10 s → 10 min backoff for up to 1 day | |
| **Image cleanup** | Cloud Scheduler calls `/studies/purge` daily at 03:00 Toronto time | |
| **Cost** | billing budget CA$5 | email at 50 / 90 / 100 % |
| **In the UI** | Monitoring page alerts + Demo page component status lights and timings | |

Alert policy definitions are version-controlled in [`infra/monitoring/`](infra/monitoring/). Logs: `gcloud run services logs read triage-backend --region us-central1`.

## 17. Security and privacy

- **No public endpoints.** All three Cloud Run services require Google IAM authentication (`--no-allow-unauthenticated`). Only specific identities have `roles/run.invoker`
- **Least-privilege service accounts**

  | Account | Permissions |
  |---|---|
  | `triage-backend` | DICOM editor, HL7v2 editor, read the DB secret, invoke the model (also used by Pub/Sub push and Cloud Scheduler to call the backend) |
  | `triage-model` | none; it only receives images and returns numbers |
  | `triage-ui` | invoke the backend |
  | Monitoring service agent | invoke the backend (uptime checks) |

- **Database is private.** Postgres has no public port; the firewall allows 5432 only inside the VPC, `pg_hba.conf` allows only the app user from the VPC range with SCRAM-SHA-256, and Cloud Run reaches it over Direct VPC egress. The unused default RDP firewall rule was removed
- **Secrets** (DB password) live in Secret Manager, never in code, images or environment files in git
- **Synthetic data only.** All patients are generated; ground-truth labels are kept out of DICOM and HL7
- **Data minimization.** Images are kept in the working database for only 24 h

The *Demo & internals* page deliberately exposes database rows and message contents for teaching. In a production clinical system that view would be removed, and the UI would use real sign-in (e.g. hospital SSO) instead of a typed name, plus audit logging.

## 18. Cost

Designed to run inside Google Cloud's free tier:

| Item | Why it's free/near-free |
|---|---|
| Cloud Run (3 services) | scale to zero; free tier covers demo traffic |
| e2-micro VM + 30 GB standard disk | always-free in us-central1 |
| Healthcare API | first 25,000 requests/month and first 1 GB storage free |
| Pub/Sub, Scheduler (≤3 jobs), Secret Manager, Monitoring | within free allowances |
| Model training | free Google Colab GPU |

Avoided on purpose: GKE (cluster fee), Cloud SQL (bills 24/7), GPUs. Expected cost at class-demo volume: **under $1/month**, with a $5 budget alert as a safety net. The trade-off is a ~40 s cold start for the model after it has been idle.

## 19. Results

- **Model:** 91.2 % accuracy on the 1,600-image held-out test set
- **End-to-end pipeline:** verified fully automatic (upload → Healthcare API → Pub/Sub → backend → model → report → HL7 ORU → worklist) with no manual steps. Initial validation run: 10 of 10 test studies classified correctly and ordered correctly by urgency
- **Latency:** warm model inference well under 1 s per image; a new study reaches the worklist in seconds once the model is warm
- **Honest miss:** in an early demo run a glioma was classified as meningioma with 98 % confidence, the model's known weak spot. The radiologist review step and feedback statistics are designed to catch and measure exactly this
- **Explainability testing revealed shortcut learning:** occlusion maps showed the model often relies on the skull outline and image edges rather than the tumor (section 7), so real-world accuracy is likely lower than the test score

Live numbers for any demo session appear on the *Demo & internals* scoreboard and the *Model decisions & statistics* page.

## 20. Limitations and ethics

- **Not validated for clinical use.** Trained and tested on one public dataset of single 2D JPG slices, not full 3D clinical MRI series from real scanners
- **Overconfidence.** The model frequently reports ~100 % confidence, even when wrong, so confidence alone should not be trusted. The low-confidence bump in urgency scoring rarely triggers for this reason
- **Class confusion.** Glioma vs meningioma is the weakest distinction; a glioma misread as meningioma would be ranked high instead of critical (still near the top, but not first)
- **Limited classes.** Only four categories; real brain MRI has many other findings (stroke, hemorrhage, MS) the model cannot recognize and might mislabel as "no tumor"
- **Bias and generalization.** Unknown patient demographics, scanners and acquisition settings in the dataset; performance could drop on a different hospital's population
- **Shortcut learning.** Explainability testing showed the model often relies on skull outline and framing rather than the tumor, likely because each class in the dataset comes mostly from different sources (section 7)
- **Automation bias.** Pre-filling the sign-off form with the AI's answer is convenient but can nudge radiologists to agree. A production version should consider hiding the AI label until the radiologist commits a read
- **Human in the loop.** The system only reorders the queue and drafts a preliminary report; every study is still read and signed off by a radiologist, and the report carries an explicit not-a-diagnosis disclaimer
- **Regulatory.** A real deployment would be a medical device (Health Canada / FDA) requiring clinical validation, PHIPA/HIPAA-compliant data handling, and ongoing post-market monitoring (which the feedback loop is a starting point for)

## 21. Challenges and lessons learned

| Problem | Cause | Fix |
|---|---|---|
| Dataset is JPG, Healthcare API needs DICOM | Kaggle distributes images, not scanner output | built a converter that wraps JPGs as DICOM with synthetic patients and matching HL7 orders |
| `/healthz` returned Google's 404 page on Cloud Run | Cloud Run reserves paths ending in `z` | renamed to `/health` |
| Uptime checks and Cloud Scheduler couldn't authenticate at first | GCP creates some service agents lazily | created them explicitly with `gcloud beta services identity create` |
| Upload succeeded but the client crashed | DICOM STOW returns XML by default | request `application/dicom+json` |
| Old studies showed no image in the UI | temp copy purged after 24 h | backend re-fetches from the DICOM store (the permanent copy) |
| Pub/Sub could retry while inference was still running | 60 s ack deadline vs ~40 s model cold start | raised ack deadline to 300 s |
| **Grad-CAM heatmap was unusable** | at 150 × 150 input, MobileNetV2's last layer is a 5 × 5 grid (one big blob); earlier layers are sharper but not class-specific (hotspot landed outside the head) | switched to **occlusion sensitivity**, which only uses the model's output |
| Model container crashed computing the heatmap | 100 occluded images at once needed ~2.6 GB (limit 2 GiB) | process in batches of 20 |
| **Heatmap pointed at the skull, not the tumor** | the model learned dataset shortcuts (see section 7) | removed the heatmap from the product and documented the finding |
| Late-arriving model and UI from teammates | parallel development | a fixed REST contract (`/predict` in, JSON out; `data.py` hooks in the UI) meant each part plugged in without rework |

## 22. Future work

Planned as a capstone extension:

- **PACS / RIS integration:** DICOM C-STORE from a real modality or PACS, worklist results pushed back to a RIS
- **Order reconciliation:** consume HL7 orders, match them to images, alert on images with no order and vice versa
- **FHIR:** write results as FHIR `DiagnosticReport` resources alongside HL7
- **Better model:** skull stripping and cropping to the brain before training, balancing data sources across classes, testing on images from a different source than training, full 3D series, more finding types, a segmentation model for true tumor outlines, confidence calibration, then bringing back an explainability view once the model focuses on the right regions
- **Retraining from feedback:** use radiologist sign-offs to monitor drift and retrain
- **Production hardening:** real sign-in (SSO) and audit log, CI/CD with GitHub Actions, Pub/Sub dead-letter topic, STAT notifications to on-call radiologists

## 23. Developer guide

### Access for teammates

Ask Tim to grant your Google account `roles/run.invoker` on the services you need, then:

```bash
gcloud auth login
gcloud config set project brain-mri-triage-dc26
# Open the UI at http://localhost:8501 (leave this running)
gcloud run services proxy triage-ui --region us-central1 --port 8501
# Call the backend directly
curl -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
  https://triage-backend-1055320985255.us-central1.run.app/health
```

### Deploying

```bash
gcloud run deploy triage-backend --source backend  --region us-central1
gcloud run deploy triage-model   --source model    --region us-central1
gcloud run deploy triage-ui      --source Frontend --region us-central1
```

Pushing to GitHub does **not** deploy; only `gcloud run deploy` changes what's running.

### Database migrations

The DB has no public IP, so migrations run through an SSH tunnel:

```bash
# Terminal 1: tunnel (leave running)
gcloud compute ssh triage-db --zone=us-central1-a -- -N -L 5433:localhost:5432
# Terminal 2, in backend/ with .env: DATABASE_URL=postgresql+psycopg://triage:PASSWORD@localhost:5433/triage
.venv/bin/alembic revision --autogenerate -m "describe change"
.venv/bin/alembic upgrade head
```

### Running the backend locally

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
gcloud auth application-default login
uvicorn app.main:app --reload --port 8000      # with the DB tunnel running
```

### Sending test data from the command line

The UI's demo page is the easiest way. The CLI tool sends any number of Testing images and writes true labels to `data/manifest.csv`:

```bash
# Unzip the Kaggle dataset into data/ first (Testing/ and Training/ folders)
backend/.venv/bin/python tools/seed.py data/Testing --limit 5 --start 1000
```

Use a new `--start` each run to avoid duplicate accession numbers.

## 24. Repository layout

```
backend/                      FastAPI service (Cloud Run: triage-backend)
  app/
    main.py, config.py, db.py, models.py, schemas.py
    routers/   ingest.py      Pub/Sub push endpoint
               studies.py     studies, images, inference, purge
               worklist.py    claim / release / sign-off
               monitoring.py  /health/queue
               demo.py        demo + system internals
    services/  healthcare.py  Google Healthcare API client (DICOMweb + HL7v2)
               pipeline.py    ingest → inference → report → worklist
               model_client.py calls triage-model
               urgency.py     urgency scoring
               report.py      AI report + HL7 ORU builder
               demo.py        demo sender, scoreboard, reset
  demo_images/                40 Testing images (10 per class) for the demo sender
  migrations/                 Alembic schema history
model/                        TensorFlow model service (Cloud Run: triage-model)
  app.py                      /predict, /health
  brain_tumor_mobilenetv2_model.keras
Frontend/                     Streamlit UI (Cloud Run: triage-ui)
  app.py, ui.py, data.py      navigation, styling, backend API hooks
  views/                      monitoring, live_tasks, task_detail, model_stats, worklist, demo
Notebook/                     model training notebook (Colab)
tools/seed.py                 CLI: Kaggle JPG → DICOM + HL7 ORM → Healthcare API
infra/monitoring/             Cloud Monitoring alert policy definitions
docs/                         final report PDF, model card, runbook, decision log
  loadtest/                   Cloud Run load-test results
```
