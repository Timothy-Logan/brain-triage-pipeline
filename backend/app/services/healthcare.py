"""
Google Cloud Healthcare API client: DICOMweb + HL7v2.

Auth uses Application Default Credentials:
  - Cloud Run: the triage-backend service account
  - Local dev: `gcloud auth application-default login`
"""

import base64
import re
from dataclasses import dataclass
from functools import lru_cache

import google.auth
from google.auth.transport.requests import AuthorizedSession

from app.config import settings

HEALTHCARE_BASE = "https://healthcare.googleapis.com/v1"
SCOPES = ["https://www.googleapis.com/auth/cloud-healthcare"]

# Pub/Sub DICOM notifications carry the instance path as the message data
_INSTANCE_PATH = re.compile(
    r"dicomWeb/studies/(?P<study>[^/]+)/series/(?P<series>[^/]+)/instances/(?P<instance>[^/]+)$"
)


@dataclass(frozen=True)
class InstanceRef:
    study_uid: str
    series_uid: str
    instance_uid: str

    @property
    def path(self) -> str:
        return f"studies/{self.study_uid}/series/{self.series_uid}/instances/{self.instance_uid}"


@lru_cache
def _session() -> AuthorizedSession:
    credentials, _ = google.auth.default(scopes=SCOPES)
    return AuthorizedSession(credentials)


# ---------- DICOM ----------

def parse_instance_path(path: str) -> InstanceRef:
    match = _INSTANCE_PATH.search(path.strip())
    if not match:
        raise ValueError(f"Not a DICOM instance path: {path}")
    return InstanceRef(match["study"], match["series"], match["instance"])


def retrieve_instance(ref: InstanceRef) -> bytes:
    url = f"{settings.dicomweb_base}/{ref.path}"
    resp = _session().get(url, headers={"Accept": "application/dicom; transfer-syntax=*"}, timeout=60)
    resp.raise_for_status()
    return resp.content


def instance_metadata(ref: InstanceRef) -> dict:
    url = f"{settings.dicomweb_base}/{ref.path}/metadata"
    resp = _session().get(url, headers={"Accept": "application/dicom+json"}, timeout=30)
    resp.raise_for_status()
    return resp.json()[0]


def tag_value(metadata: dict, tag: str) -> str | None:
    """Pull a single value out of DICOM JSON, e.g. tag_value(md, '00080050')."""
    element = metadata.get(tag, {})
    values = element.get("Value") or []
    if not values:
        return None
    value = values[0]
    if isinstance(value, dict):  # PersonName
        return value.get("Alphabetic")
    return str(value)


def store_instance(dicom_bytes: bytes) -> dict:
    url = f"{settings.dicomweb_base}/studies"
    resp = _session().post(
        url, data=dicom_bytes, headers={"Content-Type": "application/dicom", "Accept": "application/dicom+json"}, timeout=60
    )
    resp.raise_for_status()
    return resp.json() if resp.content else {}


# ---------- HL7v2 ----------

def create_hl7_message(raw_message: str) -> str:
    """Store an HL7v2 message (segments separated by \\r). Returns the message resource name."""
    url = f"{HEALTHCARE_BASE}/{settings.hl7v2_store_path}/messages"
    payload = {"message": {"data": base64.b64encode(raw_message.encode()).decode()}}
    resp = _session().post(url, json=payload, timeout=30)
    resp.raise_for_status()
    return resp.json()["name"]


def get_hl7_message(name: str) -> dict:
    resp = _session().get(f"{HEALTHCARE_BASE}/{name}", params={"view": "FULL"}, timeout=30)
    resp.raise_for_status()
    return resp.json()
