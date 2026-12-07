from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.models import Study, WorklistItem, WorklistStatus
from app.schemas import ClaimIn, ReportOut, SignOffIn, StudyOut, WorklistEntry

router = APIRouter(prefix="/worklist", tags=["worklist"])


def _entry(item: WorklistItem) -> WorklistEntry:
    return WorklistEntry(
        id=item.id,
        urgency_score=item.urgency_score,
        status=item.status,
        assigned_to=item.assigned_to,
        created_at=item.created_at,
        study=StudyOut.model_validate(item.study),
        report=ReportOut.model_validate(item.study.report) if item.study.report else None,
    )


def _get_item(db: Session, item_id: int) -> WorklistItem:
    item = db.get(WorklistItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="worklist item not found")
    return item


@router.get("", response_model=list[WorklistEntry])
def get_worklist(
    status: list[WorklistStatus] = Query(default=[WorklistStatus.pending, WorklistStatus.in_review]),
    limit: int = 100,
    db: Session = Depends(get_db),
):
    """Highest urgency first; oldest first within the same score."""
    stmt = (
        select(WorklistItem)
        .where(WorklistItem.status.in_(status))
        .options(selectinload(WorklistItem.study).selectinload(Study.report))
        .order_by(WorklistItem.urgency_score.desc(), WorklistItem.created_at)
        .limit(min(limit, 500))
    )
    return [_entry(i) for i in db.scalars(stmt).all()]


@router.post("/{item_id}/claim", response_model=WorklistEntry)
def claim(item_id: int, body: ClaimIn, db: Session = Depends(get_db)):
    item = _get_item(db, item_id)
    if item.status != WorklistStatus.pending:
        raise HTTPException(status_code=409, detail=f"item is {item.status.value}")
    item.status = WorklistStatus.in_review
    item.assigned_to = body.radiologist
    db.commit()
    return _entry(item)


@router.post("/{item_id}/release", response_model=WorklistEntry)
def release(item_id: int, body: ClaimIn, db: Session = Depends(get_db)):
    item = _get_item(db, item_id)
    if item.status != WorklistStatus.in_review or item.assigned_to != body.radiologist:
        raise HTTPException(status_code=409, detail="not claimed by this radiologist")
    item.status = WorklistStatus.pending
    item.assigned_to = None
    db.commit()
    return _entry(item)


@router.post("/{item_id}/complete", response_model=WorklistEntry)
def complete(item_id: int, body: SignOffIn, db: Session = Depends(get_db)):
    item = _get_item(db, item_id)
    if item.status != WorklistStatus.in_review or item.assigned_to != body.radiologist:
        raise HTTPException(status_code=409, detail="claim the item before signing off")

    rpt = item.study.report
    if rpt:
        rpt.radiologist_notes = body.notes
        rpt.signed_off_by = body.radiologist
        rpt.signed_off_at = datetime.now(timezone.utc)
        if body.label:
            rpt.radiologist_label = body.label
            predicted = item.study.inference.predicted_class if item.study.inference else None
            rpt.radiologist_agrees = (predicted == body.label) if predicted else None
    item.status = WorklistStatus.completed
    db.commit()
    return _entry(item)
