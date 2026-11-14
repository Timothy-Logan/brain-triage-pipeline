from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Study, StudyStatus
from app.schemas import InferenceIn, ReportOut, StudyDetail, StudyOut
from app.services import pipeline

router = APIRouter(prefix="/studies", tags=["studies"])


def _get_study(db: Session, study_id: int) -> Study:
    study = db.get(Study, study_id)
    if not study:
        raise HTTPException(status_code=404, detail="study not found")
    return study


@router.get("", response_model=list[StudyOut])
def list_studies(status: StudyStatus | None = None, limit: int = 50, db: Session = Depends(get_db)):
    """Model service polls ?status=received to find images awaiting inference."""
    stmt = select(Study).order_by(Study.received_at).limit(min(limit, 200))
    if status:
        stmt = stmt.where(Study.status == status)
    return db.scalars(stmt).all()


@router.get("/{study_id}", response_model=StudyDetail)
def get_study(study_id: int, db: Session = Depends(get_db)):
    return _get_study(db, study_id)


@router.get("/{study_id}/image")
def get_image(study_id: int, db: Session = Depends(get_db)):
    """Raw DICOM bytes for the model service."""
    study = _get_study(db, study_id)
    if study.image_data is None:
        raise HTTPException(status_code=410, detail="image purged from temp storage")
    return Response(content=study.image_data, media_type="application/dicom")


@router.post("/{study_id}/inference", response_model=ReportOut)
def post_inference(study_id: int, result: InferenceIn, db: Session = Depends(get_db)):
    """Model service posts its prediction here; triggers scoring, report, ORU, and worklist."""
    study = _get_study(db, study_id)
    if study.status == StudyStatus.failed:
        raise HTTPException(status_code=409, detail="study is in failed state")
    return pipeline.record_inference(db, study, result)


@router.post("/purge")
def purge(db: Session = Depends(get_db)):
    """Clear expired images from temp storage (call from Cloud Scheduler)."""
    return {"purged": pipeline.purge_expired_images(db)}
