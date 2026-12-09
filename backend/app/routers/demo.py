"""
Demo + system-internals endpoints for the in-class demo.
Synthetic data only. Not something to expose in a real clinical system.
"""

import base64
import io
import logging
import time
from datetime import datetime, timezone
from typing import Literal

import pydicom
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import DemoCase, Inference, Report, Study, StudyStatus, WorklistItem
from app.services import demo, healthcare, model_client, pipeline, validation

log = logging.getLogger(__name__)
router = APIRouter(prefix="/demo", tags=["demo"])


class SendIn(BaseModel):
    label: Literal["random", "glioma", "meningioma", "notumor", "pituitary"] = "random"
    count: int = Field(default=1, ge=1, le=10)


@router.get("/classes")
def classes():
    return demo.available()


@router.post("/send")
def send(body: SendIn, db: Session = Depends(get_db)):
    try:
        return {"sent": demo.send(db, body.label, body.count)}
    except Exception as exc:
        log.exception("Demo send failed")
        raise HTTPException(status_code=502, detail=f"demo send failed: {exc}") from exc


class BadIn(BaseModel):
    kind: Literal["blank", "wrong_modality", "too_small"] = "blank"


@router.post("/send-bad")
def send_bad(body: BadIn):
    try:
        return demo.send_bad(body.kind)
    except Exception as exc:
        log.exception("Demo bad send failed")
        raise HTTPException(status_code=502, detail=f"demo send failed: {exc}") from exc


@router.post("/validate")
async def validate(request: Request):
    """Run the pipeline input check on an uploaded file. 200 if OK, 422 with the reasons if not."""
    try:
        validation.check(await request.body())
    except validation.InputCheckError as exc:
        raise HTTPException(status_code=422, detail={"input_check": "failed", "problems": exc.problems}) from exc
    return {"input_check": "passed"}


@router.get("/results")
def results(db: Session = Depends(get_db)):
    return demo.results(db)


@router.post("/reset")
def reset(db: Session = Depends(get_db)):
    return demo.reset(db)


# ---------- System internals ----------

def _timed(fn):
    start = time.perf_counter()
    try:
        detail = fn()
        return {"ok": True, "ms": int((time.perf_counter() - start) * 1000), "detail": detail}
    except Exception as exc:
        return {"ok": False, "ms": int((time.perf_counter() - start) * 1000), "detail": str(exc)[:200]}


def _store_get(kind: str, name: str):
    url = f"{healthcare.HEALTHCARE_BASE}/{settings.dataset_path}/{kind}/{name}"
    resp = healthcare._session().get(url, timeout=15)
    resp.raise_for_status()
    return name


def _row(obj, skip=("image_data",)) -> dict:
    out = {}
    for col in obj.__table__.columns:
        if col.name in skip:
            continue
        value = getattr(obj, col.name)
        if hasattr(value, "value"):  # enums
            value = value.value
        if isinstance(value, str) and len(value) > 120:
            value = value[:120] + "…"
        out[col.name] = value
    if "image_data" in skip and hasattr(obj, "image_data"):
        out["image_bytes"] = len(obj.image_data) if obj.image_data else 0
    return out


@router.get("/system")
def system(db: Session = Depends(get_db)):
    components = {
        "postgres": _timed(lambda: db.execute(text("SELECT version()")).scalar().split(",")[0]),
        "dicom_store": _timed(lambda: _store_get("dicomStores", settings.dicom_store)),
        "hl7v2_store": _timed(lambda: _store_get("hl7V2Stores", settings.hl7v2_store)),
        "model": model_client.health(),
    }

    pending = db.scalar(
        select(func.count(Study.id)).where(Study.status.in_([StudyStatus.received, StudyStatus.processing]))
    )
    oldest = db.scalar(
        select(func.min(Study.received_at)).where(Study.status.in_([StudyStatus.received, StudyStatus.processing]))
    )

    timing = db.execute(
        select(
            func.avg(func.extract("epoch", Study.received_at - Study.notified_at)),
            func.avg(Inference.latency_ms),
            func.avg(func.extract("epoch", Report.created_at - Study.received_at)),
            func.avg(func.extract("epoch", Report.created_at - func.coalesce(Study.notified_at, Study.received_at))),
        )
        .select_from(Study)
        .join(Inference, Inference.study_id == Study.id)
        .join(Report, Report.study_id == Study.id)
        .where(Study.received_at > func.now() - text("interval '1 day'"))
    ).one()

    tables = {}
    for name, model in (
        ("studies", Study),
        ("inferences", Inference),
        ("reports", Report),
        ("worklist", WorklistItem),
        ("demo_cases", DemoCase),
    ):
        order = model.__table__.primary_key.columns.values()[0]
        latest = db.scalars(select(model).order_by(order.desc()).limit(5)).all()
        tables[name] = {
            "count": db.scalar(select(func.count()).select_from(model)),
            "latest": [_row(r) for r in latest],
        }

    return {
        "checked_at": datetime.now(timezone.utc),
        "components": components,
        "queue": {
            "pending_inference": pending,
            "oldest_pending_minutes": round((datetime.now(timezone.utc) - oldest).total_seconds() / 60, 1)
            if oldest
            else 0.0,
        },
        "timing_last_24h_seconds": {
            "notification_to_ingest": round(timing[0], 2) if timing[0] is not None else None,
            "model_latency": round(timing[1] / 1000, 2) if timing[1] is not None else None,
            "ingest_to_worklist": round(timing[2], 2) if timing[2] is not None else None,
            "end_to_end": round(timing[3], 2) if timing[3] is not None else None,
        },
        "database": {
            "size": db.scalar(text("SELECT pg_size_pretty(pg_database_size(current_database()))")),
            "tables": tables,
        },
        "resources": {
            "project": settings.gcp_project,
            "region": settings.gcp_location,
            "dataset": settings.healthcare_dataset,
            "dicom_store": settings.dicom_store,
            "hl7v2_store": settings.hl7v2_store,
            "model_url": settings.model_url,
        },
    }


@router.get("/studies/{study_id}/dicom-tags")
def dicom_tags(study_id: int, db: Session = Depends(get_db)):
    study = db.get(Study, study_id)
    if not study:
        raise HTTPException(status_code=404, detail="study not found")
    ds = pydicom.dcmread(io.BytesIO(pipeline._image_bytes(db, study)), stop_before_pixels=True)
    tags = []
    for elem in [*ds.file_meta, *ds]:
        tags.append(
            {
                "tag": f"({elem.tag.group:04X},{elem.tag.element:04X})",
                "keyword": elem.keyword or elem.name,
                "vr": elem.VR,
                "value": str(elem.value)[:200],
            }
        )
    return tags


@router.get("/studies/{study_id}/hl7")
def hl7_pair(study_id: int, db: Session = Depends(get_db)):
    """The incoming ORM order and the outgoing ORU result for one study."""
    study = db.get(Study, study_id)
    if not study:
        raise HTTPException(status_code=404, detail="study not found")

    orm = None
    if study.accession_number:
        url = f"{healthcare.HEALTHCARE_BASE}/{settings.hl7v2_store_path}/messages"
        resp = healthcare._session().get(
            url, params={"filter": 'messageType = "ORM"', "view": "RAW_ONLY", "pageSize": 200}, timeout=30
        )
        resp.raise_for_status()
        for msg in resp.json().get("hl7V2Messages", []):
            raw = base64.b64decode(msg.get("data", "")).decode(errors="replace")
            if f"|{study.accession_number}|" in raw:
                orm = raw.replace("\r", "\n")
                break

    oru = study.report.hl7_message.replace("\r", "\n") if study.report and study.report.hl7_message else None
    return {"accession": study.accession_number, "orm": orm, "oru": oru}
