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


def health() -> dict:
    """Ping the model service. A cold start can take ~20 s."""
    if not enabled():
        return {"ok": False, "detail": "MODEL_URL not set"}
    import time

    start = time.perf_counter()
    try:
        resp = requests.get(
            f"{settings.model_url.rstrip('/')}/health",
            headers={"Authorization": f"Bearer {_token()}"},
            timeout=60,
        )
        ms = int((time.perf_counter() - start) * 1000)
        body = resp.json() if resp.ok else {}
        return {"ok": resp.ok, "ms": ms, "model_version": body.get("model_version"), "detail": f"HTTP {resp.status_code}"}
    except Exception as exc:
        return {"ok": False, "ms": int((time.perf_counter() - start) * 1000), "detail": str(exc)[:200]}


def explain(dicom_bytes: bytes) -> bytes:
    """Occlusion heatmap PNG for the predicted class."""
    if not enabled():
        raise ModelNotConfigured("MODEL_URL is not set")
    resp = requests.post(
        f"{settings.model_url.rstrip('/')}/explain",
        data=dicom_bytes,
        headers={"Content-Type": "application/dicom", "Authorization": f"Bearer {_token()}"},
        timeout=settings.model_timeout_seconds,
    )
    resp.raise_for_status()
    return resp.content
