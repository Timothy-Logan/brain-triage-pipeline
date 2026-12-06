"""
Client for the triage-model Cloud Run service.

POST {MODEL_URL}/predict with raw DICOM bytes -> InferenceIn.
Authenticates with a Google identity token for the model's URL.
"""

import logging

import google.auth.transport.requests
import google.oauth2.id_token
import requests

from app.config import settings
from app.schemas import InferenceIn

log = logging.getLogger(__name__)


class ModelNotConfigured(RuntimeError):
    pass


def enabled() -> bool:
    return bool(settings.model_url)


def _token() -> str:
    auth_req = google.auth.transport.requests.Request()
    return google.oauth2.id_token.fetch_id_token(auth_req, settings.model_url)


def predict(dicom_bytes: bytes) -> InferenceIn:
    if not enabled():
        raise ModelNotConfigured("MODEL_URL is not set")

    resp = requests.post(
        f"{settings.model_url.rstrip('/')}/predict",
        data=dicom_bytes,
        headers={"Content-Type": "application/dicom", "Authorization": f"Bearer {_token()}"},
        timeout=settings.model_timeout_seconds,
    )
    resp.raise_for_status()
    return InferenceIn.model_validate(resp.json())
