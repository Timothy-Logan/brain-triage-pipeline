"""
Pub/Sub push endpoint for DICOM store notifications.

Return 2xx = ack (message done). Return 5xx = Pub/Sub retries.
Malformed messages are acked so they don't retry forever.
"""

import base64
import logging

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import StudyStatus
from app.schemas import PubSubPush
from app.services import healthcare, model_client, pipeline

log = logging.getLogger(__name__)
router = APIRouter(prefix="/pubsub", tags=["ingest"])


@router.post("/dicom", status_code=204)
def dicom_notification(push: PubSubPush, db: Session = Depends(get_db)):
    if not push.message.data:
        log.warning("Empty Pub/Sub message %s, acking", push.message.messageId)
        return Response(status_code=204)

    try:
        path = base64.b64decode(push.message.data).decode()
        ref = healthcare.parse_instance_path(path)
    except Exception:
        log.exception("Unparseable DICOM notification %s, acking", push.message.messageId)
        return Response(status_code=204)

    try:
        study = pipeline.ingest_instance(db, ref, notified_at=push.message.publishTime)
    except Exception as exc:
        log.exception("Ingest failed for %s", ref.instance_uid)
        raise HTTPException(status_code=500, detail="ingest failed") from exc

    if study.status == StudyStatus.failed:
        return Response(status_code=204)  # rejected by the input check: ack, don't retry

    if model_client.enabled():
        try:
            pipeline.run_inference(db, study)
        except Exception as exc:
            log.exception("Inference failed for study id %s, Pub/Sub will retry", study.id)
            raise HTTPException(status_code=500, detail="inference failed") from exc

    return Response(status_code=204)
