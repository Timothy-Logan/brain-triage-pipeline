import logging

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.models import Study, StudyStatus
from app.schemas import InferenceIn, ReportOut, StudyDetail
from app.services import model_client, pipeline

log = logging.getLogger(__name__)
router = APIRouter(prefix="/studies", tags=["studies"])


def _get_study(db: Session, study_id: int) -> Study:
    study = db.get(Study, study_id)
    if not study:
        raise HTTPException(status_code=404, detail="study not found")
    return study


def _require_model() -> None:
    if not model_client.enabled():
        raise HTTPException(status_code=503, detail="model service not configured (MODEL_URL)")


@router.get("", response_model=list[StudyDetail])
def list_studies(status: StudyStatus | None = None, limit: int = 100, db: Session = Depends(get_db)):
    """Newest first, with inference and report included."""
    stmt = (
        select(Study)
        .options(selectinload(Study.inference), selectinload(Study.report))
        .order_by(Study.received_at.desc())
        .limit(min(limit, 500))
    )
    if status:
        stmt = stmt.where(Study.status == status)
    return db.scalars(stmt).all()


@router.get("/{study_id}", response_model=StudyDetail)
def get_study(study_id: int, db: Session = Depends(get_db)):
    return _get_study(db, study_id)


@router.get("/{study_id}/image")
def get_image(study_id: int, db: Session = Depends(get_db)):
    """Raw DICOM bytes."""
    study = _get_study(db, study_id)
    try:
        data = pipeline._image_bytes(db, study)  # re-fetches from the DICOM store if purged
    except Exception as exc:
        log.exception("Could not load image for study id %s", study_id)
        raise HTTPException(status_code=502, detail="image unavailable") from exc
    return Response(content=data, media_type="application/dicom")


@router.post("/{study_id}/inference", response_model=ReportOut)
def post_inference(study_id: int, result: InferenceIn, db: Session = Depends(get_db)):
    """Manually post a model result (testing / external models)."""
    study = _get_study(db, study_id)
    if study.status == StudyStatus.failed:
        raise HTTPException(status_code=409, detail="study is in failed state")
    return pipeline.record_inference(db, study, result)


@router.post("/{study_id}/infer", response_model=ReportOut)
def infer(study_id: int, db: Session = Depends(get_db)):
    """Run (or re-run) the model on one study. Replaces any existing result."""
    _require_model()
    study = _get_study(db, study_id)
    try:
        return pipeline.run_inference(db, study, rerun=True)
    except Exception as exc:
        log.exception("Inference failed for study id %s", study_id)
        raise HTTPException(status_code=502, detail=f"inference failed: {exc}") from exc


@router.post("/infer-pending")
def infer_pending(limit: int = 25, db: Session = Depends(get_db)):
    """Run the model on studies still waiting for a result (backlog recovery)."""
    _require_model()
    pending = db.scalars(
        select(Study)
        .where(Study.status.in_([StudyStatus.received, StudyStatus.processing]))
        .order_by(Study.received_at)
        .limit(min(limit, 100))
    ).all()

    done, failed = [], []
    for study in pending:
        try:
            pipeline.run_inference(db, study)
            done.append(study.id)
        except Exception:
            log.exception("Backlog inference failed for study id %s", study.id)
            failed.append(study.id)
    return {"processed": done, "failed": failed}


@router.post("/purge")
def purge(db: Session = Depends(get_db)):
    """Clear expired images from temp storage (called daily by Cloud Scheduler)."""
    return {"purged": pipeline.purge_expired_images(db)}


@router.get("/{study_id}/heatmap")
def heatmap(study_id: int, db: Session = Depends(get_db)):
    """PNG showing which regions drove the model's prediction (occlusion sensitivity)."""
    _require_model()
    study = _get_study(db, study_id)
    try:
        png = model_client.explain(pipeline._image_bytes(db, study))
    except Exception as exc:
        log.exception("Heatmap failed for study id %s", study_id)
        raise HTTPException(status_code=502, detail=f"heatmap failed: {exc}") from exc
    return Response(content=png, media_type="image/png")
