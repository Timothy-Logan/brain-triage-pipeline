import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Inference, Report, Study, StudyStatus, WorklistItem
from app.schemas import InferenceIn
from app.services import healthcare, model_client, report, urgency, validation

log = logging.getLogger(__name__)

IMAGE_TTL = timedelta(hours=24)


def ingest_instance(db: Session, ref: healthcare.InstanceRef, notified_at: datetime | None = None) -> Study:
    """Pull a new instance from the DICOM store into the temp DB. Idempotent."""
    existing = db.scalar(select(Study).where(Study.instance_uid == ref.instance_uid))
    if existing:
        log.info("Instance %s already ingested (study id %s)", ref.instance_uid, existing.id)
        return existing

    metadata = healthcare.instance_metadata(ref)
    dicom_bytes = healthcare.retrieve_instance(ref)

    check_error = None
    try:
        validation.check(dicom_bytes)
    except validation.InputCheckError as exc:
        check_error = f"Input check failed: {exc}"
        log.warning("PIPELINE CHECK FAILED for instance %s: %s", ref.instance_uid, exc)

    study = Study(
        study_uid=ref.study_uid,
        series_uid=ref.series_uid,
        instance_uid=ref.instance_uid,
        accession_number=healthcare.tag_value(metadata, "00080050"),
        patient_id=healthcare.tag_value(metadata, "00100020"),
        patient_name=healthcare.tag_value(metadata, "00100010"),
        modality=healthcare.tag_value(metadata, "00080060"),
        status=StudyStatus.failed if check_error else StudyStatus.received,
        error=check_error,
        notified_at=notified_at,
        image_data=dicom_bytes,
        expires_at=datetime.now(timezone.utc) + IMAGE_TTL,
    )
    db.add(study)
    db.commit()
    log.info("Ingested instance %s as study id %s (%s)", ref.instance_uid, study.id, study.status.value)
    return study


def _image_bytes(db: Session, study: Study) -> bytes:
    """Temp copy if we still have it, otherwise re-fetch from the DICOM store."""
    if study.image_data is not None:
        return study.image_data
    ref = healthcare.InstanceRef(study.study_uid, study.series_uid, study.instance_uid)
    data = healthcare.retrieve_instance(ref)
    study.image_data = data
    study.expires_at = datetime.now(timezone.utc) + IMAGE_TTL
    db.commit()
    return data


def run_inference(db: Session, study: Study, rerun: bool = False) -> Report:
    """Send the study's image to the model service and record the result."""
    if study.status == StudyStatus.failed:
        raise ValueError(study.error or "study failed the input check")
    if study.report and not rerun:
        return study.report

    image = _image_bytes(db, study)
    study.status = StudyStatus.processing
    study.error = None
    db.commit()

    try:
        t0 = time.perf_counter()
        result = model_client.predict(image)
        latency_ms = int((time.perf_counter() - t0) * 1000)
    except Exception as exc:
        # Back to the queue so the backlog alert sees it; error shown in the UI
        study.status = StudyStatus.received
        study.error = f"inference failed: {exc}"[:2000]
        db.commit()
        raise

    return record_inference(db, study, result, replace=rerun, latency_ms=latency_ms)


def record_inference(
    db: Session, study: Study, result: InferenceIn, replace: bool = False, latency_ms: int | None = None
) -> Report:
    """Store model output, score it, write the report, send ORU, queue for radiologists."""
    if study.report and not replace:
        return study.report

    if replace:
        for obj in (study.inference, study.report, study.worklist_item):
            if obj is not None:
                db.delete(obj)
        db.flush()
        db.expire(study, ["inference", "report", "worklist_item"])

    db.add(
        Inference(
            study_id=study.id,
            model_version=result.model_version,
            predicted_class=result.predicted_class,
            probabilities=result.probabilities,
            confidence=result.confidence,
            latency_ms=latency_ms,
        )
    )
    study.status = StudyStatus.inferred

    score, level = urgency.score(result.probabilities)
    findings, impression = report.build_report(
        result.predicted_class,
        result.probabilities,
        result.confidence,
        result.model_version,
        score,
        level,
    )

    oru = report.build_oru(
        study.patient_id,
        study.patient_name,
        study.accession_number,
        study.study_uid,
        findings,
        impression,
        score,
        level,
    )
    hl7_name = None
    try:
        hl7_name = healthcare.create_hl7_message(oru)
    except Exception:
        # Don't block the worklist if HL7 delivery fails; it's logged and retryable
        log.exception("Failed to send ORU for study id %s", study.id)

    rpt = Report(
        study_id=study.id,
        urgency_score=score,
        urgency_level=level,
        findings=findings,
        impression=impression,
        hl7_message_name=hl7_name,
        hl7_message=oru,
    )
    db.add(rpt)
    db.add(WorklistItem(study_id=study.id, urgency_score=score))
    study.status = StudyStatus.reported
    study.error = None
    db.commit()
    db.refresh(study)
    log.info("Study id %s reported: %s %s (%s)", study.id, result.predicted_class, level, score)
    return rpt


def mark_failed(db: Session, study: Study, error: str) -> None:
    study.status = StudyStatus.failed
    study.error = error[:2000]
    db.commit()


def purge_expired_images(db: Session) -> int:
    """Null out image bytes past their TTL. Metadata, reports, worklist are kept."""
    result = db.execute(
        update(Study)
        .where(Study.expires_at < datetime.now(timezone.utc), Study.image_data.is_not(None))
        .values(image_data=None)
    )
    db.commit()
    return result.rowcount
