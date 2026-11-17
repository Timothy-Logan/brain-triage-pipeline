# Brain MRI Triage Pipeline

AI-assisted triage for brain MRI. Images arrive through the Google Cloud Healthcare API (DICOM + HL7v2), a model classifies them (glioma / meningioma / pituitary / no tumor), the backend assigns an urgency score and AI report, sends an HL7 ORU result, and queues the study on a radiologist worklist sorted by urgency.

> AI output is a preliminary triage aid only, not a diagnosis.

## Architecture

```
Kaggle JPG ─▶ tools/seed.py ─▶ HL7 ORM ─▶ HL7v2 store
                            └▶ DICOM   ─▶ DICOM store ─▶ Pub/Sub ─▶ Cloud Run backend ─▶ Postgres (VM)
                                                                          ▲      │
                                              model service ──────────────┘      ├▶ urgency score + report
                                              (GET image, POST results)          ├▶ HL7 ORU ─▶ HL7v2 store
                                                                                 └▶ radiologist worklist
```

| Component | Where |
|---|---|
| Project | `brain-mri-triage-dc26` (us-central1) |
| Healthcare dataset | `brain-mri-dataset` → `brain-mri-dicom`, `brain-mri-hl7v2` |
| Backend | Cloud Run `triage-backend` (FastAPI) |
| Database | Postgres 15 on e2-micro VM `triage-db` (private IP only) |
| Events | Pub/Sub `dicom-new-instance` → push to `/pubsub/dicom` |
| Cleanup | Cloud Scheduler `purge-expired-images` daily 3 AM ET (images kept 24h) |
| Monitoring | Uptime checks + email alerts on `/health` and `/health/queue` |

## Model integration contract

The backend never calls the model. The model service **pulls** work and **pushes** results.

**1. Find images waiting for inference**
```
GET /studies?status=received
```
Returns a list of studies; use each `id`.

**2. Fetch the image**
```
GET /studies/{id}/image
```
Returns raw DICOM bytes (`application/dicom`), 8-bit grayscale, single slice. Read with `pydicom.dcmread(io.BytesIO(resp.content)).pixel_array`. Returns `410` if the image has been purged.

**3. Post the result**
```
POST /studies/{id}/inference
Content-Type: application/json

{
  "predicted_class": "meningioma",
  "probabilities": {"glioma": 0.10, "meningioma": 0.78, "pituitary": 0.07, "notumor": 0.05},
  "confidence": 0.78,
  "model_version": "effnet-b0-v1"
}
```
- Class names must be exactly: `glioma`, `meningioma`, `pituitary`, `notumor`
- Probabilities should cover all four classes and sum to ~1.0
- Posting triggers urgency scoring, the AI report, the HL7 ORU, and the worklist entry

### Auth
The service is private. Every request needs a Google identity token:
```bash
curl -H "Authorization: Bearer $(gcloud auth print-identity-token)" https://triage-backend-1055320985255.us-central1.run.app/health
```
Ask Tim to grant your Google account (or the model's service account) `roles/run.invoker`.

## Other endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Heartbeat (checks DB) |
| GET | `/health/queue` | 200 OK / 503 if backlog over threshold |
| GET | `/studies/{id}` | Study with inference and report |
| GET | `/worklist` | Radiologist queue, highest urgency first |
| POST | `/worklist/{id}/claim` | `{"radiologist": "dr.smith"}` |
| POST | `/worklist/{id}/release` | Un-claim |
| POST | `/worklist/{id}/complete` | `{"radiologist": "dr.smith", "notes": "..."}` |

Interactive docs: `/docs` on the service URL (via `gcloud run services proxy triage-backend --region us-central1`, then http://localhost:8080/docs).

## Urgency scoring

`score = Σ (class weight × probability)`, +15 if top-class confidence < 0.6, capped at 100.

| Class | Weight |
|---|---|
| glioma | 100 |
| meningioma | 60 |
| pituitary | 50 |
| notumor | 5 |

Levels: critical ≥ 75, high ≥ 50, medium ≥ 25, low < 25. Logic lives in `backend/app/services/urgency.py`.

## Seeding test data

Download the [Kaggle dataset](https://www.kaggle.com/datasets/masoudnickparvar/brain-tumor-mri-dataset) and unzip into `data/`. Use **Testing** images only (the model trains on Training).

```bash
python tools/seed.py data/Testing --limit 10 --start 1000
```
True labels are written to `data/manifest.csv` (never into the DICOM) so results can be scored afterwards. Use a new `--start` each run to avoid duplicate accession numbers.

## Local development

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# DB tunnel (separate terminal):
gcloud compute ssh triage-db --zone=us-central1-a -- -N -L 5433:localhost:5432
# .env: DATABASE_URL=postgresql+psycopg://triage:PASSWORD@localhost:5433/triage
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

## Deploying

```bash
gcloud run deploy triage-backend --source backend --region us-central1
```
Schema changes: `alembic revision --autogenerate -m "..."` then `alembic upgrade head` through the tunnel.

## Repo layout

```
backend/
  app/
    main.py, config.py, db.py, models.py, schemas.py
    routers/   ingest, studies, worklist, monitoring
    services/  healthcare, pipeline, urgency, report
  migrations/  Alembic
  Dockerfile
tools/seed.py              JPG → DICOM + HL7 ORM uploader
infra/monitoring/          Alert policy definitions
```
