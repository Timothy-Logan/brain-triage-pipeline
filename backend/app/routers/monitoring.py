"""
Queue health for uptime-check alerting.

200 = backlog OK, 503 = backed up. Thresholds via env vars.
"pending" = ingested images still waiting on a model result.
"""

import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Study, StudyStatus, WorklistItem, WorklistStatus

router = APIRouter(prefix="/health", tags=["health"])

MAX_PENDING = int(os.getenv("QUEUE_MAX_PENDING", "25"))
MAX_AGE_MIN = int(os.getenv("QUEUE_MAX_AGE_MINUTES", "30"))


@router.get("/queue")
def queue_health(db: Session = Depends(get_db)):
    pending, oldest = db.execute(
        select(func.count(Study.id), func.min(Study.received_at)).where(
            Study.status.in_([StudyStatus.received, StudyStatus.processing])
        )
    ).one()
    failed = db.scalar(select(func.count(Study.id)).where(Study.status == StudyStatus.failed))
    worklist_pending = db.scalar(
        select(func.count(WorklistItem.id)).where(WorklistItem.status == WorklistStatus.pending)
    )

    oldest_age_min = (
        round((datetime.now(timezone.utc) - oldest).total_seconds() / 60, 1) if oldest else 0.0
    )

    problems = []
    if pending > MAX_PENDING:
        problems.append(f"{pending} images awaiting inference (max {MAX_PENDING})")
    if oldest_age_min > MAX_AGE_MIN:
        problems.append(f"oldest pending image is {oldest_age_min} min old (max {MAX_AGE_MIN})")

    body = {
        "status": "backed_up" if problems else "ok",
        "pending_inference": pending,
        "oldest_pending_minutes": oldest_age_min,
        "failed": failed,
        "worklist_pending": worklist_pending,
        "problems": problems,
    }
    return JSONResponse(body, status_code=503 if problems else 200)
