"""Data hooks for the Brain MRI Triage UI.

UI only: nothing here talks to a backend yet. Every screen calls the functions
below; they return empty results, so the app shows its empty states. When your
backend / model is ready, fill in each function (marked TODO) to return data in
the shapes described. Nothing else in the app needs to change.
"""
from __future__ import annotations

from datetime import datetime

STAGES = ["DICOM notification", "Image ready", "Inference", "HL7 report built", "On worklist"]
THRESHOLD = 0.5        # score at/above which a finding counts as flagged
LOW_CONFIDENCE = 0.6   # below this, a result goes to manual review

# Set this to a short message from your hooks to show a warning banner on every screen.
last_error: str | None = None


class NotConnected(Exception):
    """Raised by action hooks that haven't been wired up yet."""


# --------------------------------------------------------------------------- record shapes
# Study (one image moving through the model = one task):
#   {
#     "id": "STU-123", "accession": "ACC-1", "sequence": "FLAIR",
#     "received": datetime | None, "received_str": "15:28:03", "completed": datetime | None,
#     "stage": 1-5 (index into STAGES), "status": "In progress" | "Completed" | "Failed",
#     "result": "Hemorrhage suspected · 0.91", "confidence": 0.91 | None,
#     "findings": {"Intracranial hemorrhage": 0.91, ...} | None,
#     "error": str | None, "hl7": str | None, "model": "v1.2" | None,
#     "boxes": [{"x", "y", "w", "h", "label"}] (image pixels, drawn as the overlay),
#     "stage_times": {"Inference": "15:28:11", ...},
#   }
#
# Worklist item:
#   {
#     "item_id": "WL-1", "study_id": "STU-123", "priority": "STAT" | "Urgent" | "Routine",
#     "patient": "…", "sequence": "SWI", "ai": "Hemorrhage suspected · 0.91",
#     "ai_kind": "abnormal" | "normal" | "low", "waiting": "11 min",
#     "claimed_by": "Dr X" | None, "status": "open" | "completed",
#   }


# --------------------------------------------------------------------------- hooks (TODO)
def get_studies() -> list[dict]:
    """TODO: return all studies (shape above). Used by Monitoring, Live tasks, Model stats."""
    return []


def get_study(study_id: str) -> dict | None:
    """TODO: return one study by id (shape above). Used by Task detail."""
    return None


def get_image_bytes(study_id: str) -> bytes | None:
    """TODO: return the study's image as PNG/JPEG bytes. Used by Task detail."""
    return None


def run_inference(study_id: str) -> dict:
    """TODO: re-run the model on a study. 'Re-run inference' button."""
    raise NotConnected("Re-run inference isn't connected yet (data.run_inference).")


def purge(older_than_days: int) -> dict:
    """TODO: delete studies older than N days. 'Purge studies' panel."""
    raise NotConnected("Purge isn't connected yet (data.purge).")


def get_worklist() -> list[dict]:
    """TODO: return the radiologist worklist (shape above)."""
    return []


def worklist_action(item_id: str, action: str, user: str) -> dict:
    """TODO: action is 'claim', 'release' or 'complete'."""
    raise NotConnected(f"{action.capitalize()} isn't connected yet (data.worklist_action).")


def get_health() -> tuple[str, str]:
    """TODO: return (state, detail) for the backend, e.g. ("Healthy", "GET /health · 120 ms").
    state is one of "Healthy", "Degraded", "Down"."""
    return "Not connected", "Connect data.get_health()"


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
