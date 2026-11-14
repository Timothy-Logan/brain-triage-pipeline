import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Inference, Report, Study, StudyStatus, WorklistItem
from app.schemas import InferenceIn
from app.services import healthcare, report, urgency

log = logging.getLogger(__name__)

IMAGE_TTL = timedelta(hours=24)


def ingest_instance(db: Session, ref: healthcare.InstanceRef) -> Study:
    """Pull a new instance from the DICOM store into the temp DB. Idempotent."""
    existing = db.scalar(select(Study).where(Study.instance_uid == ref.instance_uid))
    if existing:
        log.info("Instance %s already ingested (study id %s)", ref.instance_uid, existing.id)
        return existing

    metadata = healthcare.instance_metadata(ref)
    dicom_bytes = healthcare.retrieve_instance(ref)

    study = Study(
        study_uid=ref.study_uid,
        series_uid=ref.series_uid,
        instance_uid=ref.instance_uid,
        accession_number=healthcare.tag_value(metadata, "00080050"),
        patient_id=healthcare.tag_value(metadata, "00100020"),
        patient_name=healthcare.tag_value(metadata, "00100010"),
        modality=healthcare.tag_value(metadata, "00080060"),
        status=StudyStatus.received,
        image_data=dicom_bytes,
        expires_at=datetime.now(timezone.utc) + IMAGE_TTL,
    )
    db.add(study)
    db.commit()
    log.info("Ingested instance %s as study id %s", ref.instance_uid, study.id)
    return study


def record_inference(db: Session, study: Study, result: InferenceIn) -> Report:
    """Store model output, score it, write the report, send ORU, queue for radiologists."""
    if study.report:
        return study.report

    db.add(
        Inference(
            study_id=study.id,
            model_version=result.model_version,
            predicted_class=result.predicted_class,
            probabilities=result.probabilities,
            confidence=result.confidence,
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

    hl7_name = None
    try:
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
    )
    db.add(rpt)
    db.add(WorklistItem(study_id=study.id, urgency_score=score))
    study.status = StudyStatus.reported
    db.commit()
    log.info("Study id %s reported: %s (%s)", study.id, level, score)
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
