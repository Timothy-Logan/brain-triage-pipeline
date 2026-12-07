from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.models import StudyStatus, WorklistStatus


# ---------- Pub/Sub push envelope ----------

class PubSubMessage(BaseModel):
    data: str | None = None  # base64
    attributes: dict[str, str] = {}
    messageId: str | None = None
    publishTime: datetime | None = None


class PubSubPush(BaseModel):
    message: PubSubMessage
    subscription: str | None = None


# ---------- Model results (posted back by the model service) ----------

class InferenceIn(BaseModel):
    predicted_class: str
    probabilities: dict[str, float]
    confidence: float
    model_version: str


# ---------- Read models ----------

class InferenceOut(InferenceIn):
    latency_ms: int | None = None
    model_config = ConfigDict(from_attributes=True)
    created_at: datetime


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    urgency_score: float
    urgency_level: str
    findings: str
    impression: str
    hl7_message: str | None = None
    radiologist_notes: str | None
    signed_off_by: str | None
    signed_off_at: datetime | None
    radiologist_label: str | None = None
    radiologist_agrees: bool | None = None
    created_at: datetime


class StudyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    study_uid: str
    series_uid: str
    instance_uid: str
    accession_number: str | None
    patient_id: str | None
    patient_name: str | None
    modality: str | None
    status: StudyStatus
    error: str | None
    notified_at: datetime | None = None
    received_at: datetime


class WorklistEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    urgency_score: float
    status: WorklistStatus
    assigned_to: str | None
    created_at: datetime
    study: StudyOut
    report: ReportOut | None = None


class StudyDetail(StudyOut):
    inference: InferenceOut | None
    report: ReportOut | None


# ---------- Radiologist actions ----------

class ClaimIn(BaseModel):
    radiologist: str


class SignOffIn(BaseModel):
    radiologist: str
    notes: str | None = None
    label: Literal["glioma", "meningioma", "pituitary", "notumor"] | None = None
