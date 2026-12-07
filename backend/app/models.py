import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class StudyStatus(str, enum.Enum):
    received = "received"
    processing = "processing"
    inferred = "inferred"
    reported = "reported"
    failed = "failed"


class WorklistStatus(str, enum.Enum):
    pending = "pending"
    in_review = "in_review"
    completed = "completed"


class Study(Base):
    __tablename__ = "studies"

    id: Mapped[int] = mapped_column(primary_key=True)
    study_uid: Mapped[str] = mapped_column(String(128), index=True)
    series_uid: Mapped[str] = mapped_column(String(128))
    instance_uid: Mapped[str] = mapped_column(String(128), unique=True)
    accession_number: Mapped[str | None] = mapped_column(String(64), index=True)
    patient_id: Mapped[str | None] = mapped_column(String(64))
    patient_name: Mapped[str | None] = mapped_column(String(128))
    modality: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[StudyStatus] = mapped_column(Enum(StudyStatus), default=StudyStatus.received)
    error: Mapped[str | None] = mapped_column(Text)

    # Temporary image storage, purged after expires_at
    image_data: Mapped[bytes | None] = mapped_column(LargeBinary)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    inference: Mapped["Inference | None"] = relationship(back_populates="study", uselist=False)
    report: Mapped["Report | None"] = relationship(back_populates="study", uselist=False)
    worklist_item: Mapped["WorklistItem | None"] = relationship(back_populates="study", uselist=False)


class Inference(Base):
    __tablename__ = "inferences"

    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id", ondelete="CASCADE"), unique=True)
    model_version: Mapped[str] = mapped_column(String(64))
    predicted_class: Mapped[str] = mapped_column(String(32))
    probabilities: Mapped[dict] = mapped_column(JSONB)
    confidence: Mapped[float] = mapped_column(Float)
    latency_ms: Mapped[int | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    study: Mapped[Study] = relationship(back_populates="inference")


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id", ondelete="CASCADE"), unique=True)
    urgency_score: Mapped[float] = mapped_column(Float)
    urgency_level: Mapped[str] = mapped_column(String(16))
    findings: Mapped[str] = mapped_column(Text)
    impression: Mapped[str] = mapped_column(Text)
    hl7_message_name: Mapped[str | None] = mapped_column(String(256))
    hl7_message: Mapped[str | None] = mapped_column(Text)
    radiologist_notes: Mapped[str | None] = mapped_column(Text)
    signed_off_by: Mapped[str | None] = mapped_column(String(128))
    signed_off_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    radiologist_label: Mapped[str | None] = mapped_column(String(32))
    radiologist_agrees: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    study: Mapped[Study] = relationship(back_populates="report")


class WorklistItem(Base):
    __tablename__ = "worklist"

    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id", ondelete="CASCADE"), unique=True)
    urgency_score: Mapped[float] = mapped_column(Float)
    status: Mapped[WorklistStatus] = mapped_column(Enum(WorklistStatus), default=WorklistStatus.pending)
    assigned_to: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    study: Mapped[Study] = relationship(back_populates="worklist_item")

    __table_args__ = (Index("ix_worklist_status_urgency", "status", urgency_score.desc()),)


class DemoCase(Base):
    """Ground truth for demo studies. Never sent to the model or stored in the DICOM."""

    __tablename__ = "demo_cases"

    accession_number: Mapped[str] = mapped_column(String(64), primary_key=True)
    true_label: Mapped[str] = mapped_column(String(32))
    source_file: Mapped[str] = mapped_column(String(256))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
