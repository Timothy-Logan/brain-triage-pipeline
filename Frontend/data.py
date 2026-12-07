"""Data hooks for the Brain MRI Triage UI, wired to the triage-backend API.

Every screen calls the functions below. Getters return [] / None on failure and
set `last_error`, which the UI shows as a banner.

Config (env vars):
  BACKEND_URL  triage-backend Cloud Run URL
  DISPLAY_TZ   timezone for times shown in the UI (default America/Toronto)
"""
from __future__ import annotations

import io
import os
import subprocess
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests
import streamlit as st

BACKEND_URL = os.getenv("BACKEND_URL", "https://triage-backend-1055320985255.us-central1.run.app").rstrip("/")
TZ = ZoneInfo(os.getenv("DISPLAY_TZ", "America/Toronto"))

STAGES = ["DICOM notification", "Image ready", "Inference", "HL7 report built", "On worklist"]
THRESHOLD = 0.5        # score at/above which a finding counts as flagged
LOW_CONFIDENCE = 0.6   # below this, a result goes to manual review

# Set this to a short message from your hooks to show a warning banner on every screen.
last_error: str | None = None

FINDING_NAMES = {"glioma": "Glioma", "meningioma": "Meningioma", "pituitary": "Pituitary tumor"}
PRIORITY = {"critical": "STAT", "high": "Urgent", "medium": "Routine", "low": "Routine"}
SEQUENCE = "T1 MRI"


class NotConnected(Exception):
    """Raised by action hooks that haven't been wired up yet."""


# --------------------------------------------------------------------------- HTTP + auth
_token_cache: dict = {"token": None, "exp": 0.0}


def _id_token() -> str:
    """Identity token for the backend: metadata server on Cloud Run, gcloud locally."""
    if _token_cache["token"] and time.time() < _token_cache["exp"]:
        return _token_cache["token"]
    try:
        import google.auth.transport.requests
        import google.oauth2.id_token

        token = google.oauth2.id_token.fetch_id_token(google.auth.transport.requests.Request(), BACKEND_URL)
    except Exception:  # noqa: BLE001  (local dev with user credentials)
        token = subprocess.run(["gcloud", "auth", "print-identity-token"],
                               capture_output=True, text=True, check=True).stdout.strip()
    _token_cache.update(token=token, exp=time.time() + 45 * 60)
    return token


def _call(method: str, path: str, **kwargs) -> requests.Response:
    headers = kwargs.pop("headers", {})
    headers["Authorization"] = f"Bearer {_id_token()}"
    return requests.request(method, f"{BACKEND_URL}{path}", headers=headers, timeout=kwargs.pop("timeout", 30), **kwargs)


def _get_json(path: str, **kwargs):
    global last_error
    try:
        resp = _call("GET", path, **kwargs)
        resp.raise_for_status()
        last_error = None
        return resp.json()
    except Exception as exc:  # noqa: BLE001
        last_error = f"Backend unreachable ({path}): {exc}"
        return None


def _ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value).astimezone(TZ) if value else None


def _clock(dt: datetime | None) -> str:
    return dt.strftime("%H:%M:%S") if dt else ""


def _sid(api_id: int) -> str:
    return f"STU-{api_id}"


def _api_id(study_id: str) -> int:
    return int(str(study_id).removeprefix("STU-"))


def _patient(name: str | None) -> str:
    if not name:
        return "Unknown"
    last, _, first = name.partition("^")
    return f"{first.title()} {last.title()}".strip()


def _result_text(inf: dict | None) -> str:
    if not inf:
        return "Waiting for inference"
    cls, conf = inf["predicted_class"], inf["confidence"]
    if cls == "notumor":
        return f"No tumor · {conf:.2f}"
    return f"{FINDING_NAMES.get(cls, cls)} suspected · {conf:.2f}"


# --------------------------------------------------------------------------- mapping
def _to_study(s: dict) -> dict:
    inf, rpt = s.get("inference"), s.get("report")
    status_api = s["status"]
    error = s.get("error")

    if status_api == "reported":
        status, stage = "Completed", 5
    elif status_api == "failed" or (status_api == "received" and error):
        status, stage = "Failed", 3
    elif status_api == "processing":
        status, stage = "In progress", 3
    elif status_api == "inferred":
        status, stage = "In progress", 4
    else:
        status, stage = "In progress", 2

    received = _ts(s["received_at"])
    inferred_at = _ts(inf["created_at"]) if inf else None
    reported_at = _ts(rpt["created_at"]) if rpt else None

    findings = None
    if inf:
        findings = {FINDING_NAMES[c]: p for c, p in inf["probabilities"].items() if c in FINDING_NAMES}

    stage_times = {"DICOM notification": _clock(received), "Image ready": _clock(received)}
    if inferred_at:
        stage_times["Inference"] = _clock(inferred_at)
    if reported_at:
        stage_times["HL7 report built"] = _clock(reported_at)
        stage_times["On worklist"] = _clock(reported_at)

    return {
        "id": _sid(s["id"]),
        "accession": s.get("accession_number") or "",
        "sequence": SEQUENCE,
        "patient": _patient(s.get("patient_name")),
        "received": received,
        "received_str": _clock(received),
        "completed": reported_at,
        "stage": stage,
        "status": status,
        "result": error if status == "Failed" else _result_text(inf),
        "confidence": inf["confidence"] if inf else None,
        "predicted_class": inf["predicted_class"] if inf else None,
        "findings": findings,
        "error": error,
        "hl7": (rpt.get("hl7_message") or "").replace("\r", "\n") or None if rpt else None,
        "model": inf["model_version"] if inf else None,
        "urgency": rpt["urgency_score"] if rpt else None,
        "boxes": [],
        "radiologist_label": rpt.get("radiologist_label") if rpt else None,
        "radiologist_agrees": rpt.get("radiologist_agrees") if rpt else None,
        "signed_off_by": rpt.get("signed_off_by") if rpt else None,
        "stage_times": stage_times,
    }


# --------------------------------------------------------------------------- hooks
@st.cache_data(ttl=3, show_spinner=False)
def _studies_raw() -> list[dict] | None:
    return _get_json("/studies", params={"limit": 500})


def get_studies() -> list[dict]:
    """All studies (shape above). Used by Monitoring, Live tasks, Model stats."""
    raw = _studies_raw()
    return [_to_study(s) for s in raw] if raw else []


def get_study(study_id: str) -> dict | None:
    try:
        raw = _get_json(f"/studies/{_api_id(study_id)}")
    except ValueError:
        return None
    return _to_study(raw) if raw else None


@st.cache_data(ttl=600, show_spinner=False)
def get_image_bytes(study_id: str) -> bytes | None:
    """The study's DICOM converted to PNG."""
    global last_error
    try:
        resp = _call("GET", f"/studies/{_api_id(study_id)}/image")
        if resp.status_code == 410:
            return None
        resp.raise_for_status()
        import numpy as np
        import pydicom
        from PIL import Image

        pixels = pydicom.dcmread(io.BytesIO(resp.content)).pixel_array.astype("float32")
        if pixels.max() > 255:
            pixels = (pixels - pixels.min()) / max(pixels.max() - pixels.min(), 1) * 255
        buf = io.BytesIO()
        Image.fromarray(pixels.astype(np.uint8)).save(buf, format="PNG")
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001
        last_error = f"Could not load image for {study_id}: {exc}"
        return None


def run_inference(study_id: str) -> dict:
    resp = _call("POST", f"/studies/{_api_id(study_id)}/infer", timeout=150)
    resp.raise_for_status()
    st.cache_data.clear()
    return resp.json()


def purge(older_than_days: int) -> dict:
    """Clears expired temp images (the backend keeps images 24 h). older_than_days is not used."""
    resp = _call("POST", "/studies/purge")
    resp.raise_for_status()
    st.cache_data.clear()
    return resp.json()


@st.cache_data(ttl=3, show_spinner=False)
def _worklist_raw() -> list[dict] | None:
    return _get_json("/worklist", params=[("status", "pending"), ("status", "in_review"),
                                          ("status", "completed"), ("limit", 500)])


def _waiting(created: datetime | None) -> str:
    if not created:
        return ""
    mins = int((datetime.now(timezone.utc) - created).total_seconds() // 60)
    if mins < 60:
        return f"{mins} min"
    if mins < 60 * 48:
        return f"{mins // 60} h {mins % 60} min"
    return f"{mins // 1440} d"


def get_worklist() -> list[dict]:
    raw = _worklist_raw()
    if not raw:
        return []
    by_id = {s["id"]: s for s in get_studies()}
    items = []
    for w in raw:
        study = by_id.get(_sid(w["study"]["id"]), {})
        rpt = w.get("report") or {}
        cls, conf = study.get("predicted_class"), study.get("confidence")
        if conf is not None and conf < LOW_CONFIDENCE:
            kind = "low"
        elif cls and cls != "notumor":
            kind = "abnormal"
        else:
            kind = "normal"
        items.append({
            "item_id": str(w["id"]),
            "study_id": _sid(w["study"]["id"]),
            "priority": PRIORITY.get(rpt.get("urgency_level", "low"), "Routine"),
            "urgency": w["urgency_score"],
            "patient": _patient(w["study"].get("patient_name")),
            "sequence": SEQUENCE,
            "ai": study.get("result", ""),
            "ai_kind": kind,
            "predicted_class": cls,
            "waiting": _waiting(_ts(w["created_at"])),
            "claimed_by": w.get("assigned_to"),
            "status": "completed" if w["status"] == "completed" else "open",
        })
    # Highest urgency first; UI sorts by priority bucket and keeps this order within it
    items.sort(key=lambda i: -i["urgency"])
    return items


def worklist_action(item_id: str, action: str, user: str, label: str | None = None, notes: str | None = None) -> dict:
    """action is 'claim', 'release' or 'complete'."""
    if action not in {"claim", "release", "complete"}:
        raise ValueError(f"unknown action {action}")
    body = {"radiologist": user}
    if action == "complete":
        body["notes"] = notes or None
        body["label"] = label
    resp = _call("POST", f"/worklist/{item_id}/{action}", json=body)
    if resp.status_code == 409:
        raise RuntimeError(resp.json().get("detail", "conflict"))
    resp.raise_for_status()
    st.cache_data.clear()
    return resp.json()


def get_health() -> tuple[str, str]:
    """(state, detail): Healthy / Degraded (queue backed up) / Down."""
    try:
        start = time.perf_counter()
        resp = _call("GET", "/health", timeout=10)
        ms = (time.perf_counter() - start) * 1000
        if resp.status_code != 200:
            return "Down", f"GET /health · HTTP {resp.status_code}"
        queue = _call("GET", "/health/queue", timeout=10)
        if queue.status_code == 503:
            problems = "; ".join(queue.json().get("problems", [])) or "queue backed up"
            return "Degraded", problems
        return "Healthy", f"GET /health · {ms:.0f} ms"
    except Exception as exc:  # noqa: BLE001
        return "Down", f"unreachable: {exc}"


# --------------------------------------------------------------------------- UI logic (no I/O)
def get_alerts(studies: list[dict], worklist: list[dict]) -> list[dict]:
    """Alerts derived from studies and the worklist."""
    alerts = []
    for s in studies:
        if s["status"] == "Failed":
            alerts.append(dict(sev="Critical", title=f"Failed at {STAGES[max(s['stage'], 1) - 1]}",
                               detail=f"{s['id']} · {s.get('error') or s['result']}", source="Studies",
                               time=s["received_str"], study=s["id"]))
        elif s["status"] == "Completed" and s.get("confidence") is not None and s["confidence"] < LOW_CONFIDENCE:
            alerts.append(dict(sev="Warning", title="Low-confidence result needs review",
                               detail=f"{s['id']} · confidence {s['confidence']:.2f}", source="Model",
                               time=s["received_str"], study=s["id"]))
    for w in worklist:
        if w["status"] == "open" and not w["claimed_by"] and w["priority"] in {"STAT", "Urgent"}:
            alerts.append(dict(sev="Warning", title=f"{w['priority']} item unclaimed",
                               detail=f"{w['study_id']} · {w['ai']} · waiting {w['waiting']}", source="Worklist",
                               time=w["waiting"], study=w["study_id"]))
    order = {"Critical": 0, "Warning": 1, "Info": 2}
    return sorted(alerts, key=lambda a: order[a["sev"]])


def hl7_for(study: dict) -> str | None:
    """The study's own HL7 report if it has one, otherwise an ORU^R01 built from the result."""
    if study.get("hl7"):
        return study["hl7"]
    if not study.get("findings"):
        return None
    name, score = max(study["findings"].items(), key=lambda kv: kv[1])
    flagged = score >= THRESHOLD
    decision = f"Abnormal - {name} suspected" if flagged else "No acute finding"
    ts = (study.get("received") or datetime.now()).strftime("%Y%m%d%H%M%S")
    return "\n".join([
        f"MSH|^~\\&|AIPIPE|[FACILITY]|RIS|[FACILITY]|{ts}||ORU^R01|MSG{study['id']}|P|2.5.1",
        "PID|1||||[PATIENT NAME]||[DOB]|[SEX]",
        f"OBR|1|{study['accession']}||MRBRAIN^Brain MRI|||{ts}",
        f"OBX|1|ST|AI-RESULT^AI decision||{decision}||||||F",
        f"OBX|2|NM|AI-CONF^Confidence||{score:.2f}||||||F",
        f"OBX|3|ST|AI-PRIO^Priority||{'URGENT' if flagged else 'ROUTINE'}||||||F",
    ])


# --------------------------------------------------------------------------- demo + system internals
DEMO_CLASSES = ["random", "glioma", "meningioma", "notumor", "pituitary"]


def demo_send(label: str, count: int) -> list[dict]:
    resp = _call("POST", "/demo/send", json={"label": label, "count": count}, timeout=120)
    resp.raise_for_status()
    st.cache_data.clear()
    return resp.json()["sent"]


def demo_results() -> dict:
    return _get_json("/demo/results") or {"scored": 0, "correct": 0, "accuracy": None, "cases": []}


def demo_reset() -> dict:
    resp = _call("POST", "/demo/reset")
    resp.raise_for_status()
    st.cache_data.clear()
    return resp.json()


def get_system() -> dict | None:
    """Component status, queue, timing and DB snapshot. Also wakes the model up."""
    return _get_json("/demo/system", timeout=90)


def get_dicom_tags(study_id: str) -> list[dict]:
    return _get_json(f"/demo/studies/{_api_id(study_id)}/dicom-tags") or []


def get_hl7_pair(study_id: str) -> dict:
    return _get_json(f"/demo/studies/{_api_id(study_id)}/hl7", timeout=45) or {}


@st.cache_data(ttl=3600, show_spinner=False)
def _heatmap_cached(study_id: str) -> bytes:
    resp = _call("GET", f"/studies/{_api_id(study_id)}/heatmap", timeout=120)
    resp.raise_for_status()
    return resp.content


def get_heatmap(study_id: str) -> bytes | None:
    """PNG of the scan with the regions that drove the prediction highlighted."""
    global last_error
    try:
        return _heatmap_cached(study_id)
    except Exception as exc:  # noqa: BLE001
        last_error = f"Heatmap unavailable for {study_id}: {exc}"
        return None
