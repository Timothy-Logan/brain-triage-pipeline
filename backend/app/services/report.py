"""
AI report generation + HL7v2 ORU^R01 result message.
"""

import uuid
from datetime import datetime, timezone

DISPLAY_NAMES = {
    "glioma": "Glioma",
    "meningioma": "Meningioma",
    "pituitary": "Pituitary tumor",
    "notumor": "No tumor",
}

DISCLAIMER = (
    "AI-generated preliminary assessment for triage only. "
    "Not a diagnosis. Requires radiologist review."
)


def build_report(
    predicted_class: str,
    probabilities: dict[str, float],
    confidence: float,
    model_version: str,
    urgency_score: float,
    urgency_level: str,
) -> tuple[str, str]:
    """Returns (findings, impression)."""
    ranked = sorted(probabilities.items(), key=lambda kv: kv[1], reverse=True)
    prob_lines = [f"{DISPLAY_NAMES.get(c, c)}: {p * 100:.1f}%" for c, p in ranked]

    findings = "\n".join(
        [
            f"Model: {model_version}",
            "Class probabilities:",
            *[f"  - {line}" for line in prob_lines],
            f"Model confidence: {confidence * 100:.1f}%",
        ]
    )

    label = DISPLAY_NAMES.get(predicted_class, predicted_class)
    if predicted_class == "notumor":
        impression = f"No tumor detected by AI model. Urgency: {urgency_level} ({urgency_score}/100)."
    else:
        impression = f"Findings suggestive of {label}. Urgency: {urgency_level} ({urgency_score}/100)."
    if confidence < 0.6:
        impression += " Low model confidence; prioritized for review."
    impression += f" {DISCLAIMER}"

    return findings, impression


# ---------- HL7v2 ----------

def _escape(text: str) -> str:
    """Escape HL7 delimiters in free text; newlines become \\.br\\."""
    text = (
        text.replace("\\", "\\E\\")
        .replace("|", "\\F\\")
        .replace("^", "\\S\\")
        .replace("&", "\\T\\")
        .replace("~", "\\R\\")
    )
    return text.replace("\r\n", "\n").replace("\n", "\\.br\\")


def build_oru(
    patient_id: str | None,
    patient_name: str | None,
    accession_number: str | None,
    study_uid: str,
    findings: str,
    impression: str,
    urgency_score: float,
    urgency_level: str,
) -> str:
    now = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    control_id = uuid.uuid4().hex[:20]

    segments = [
        f"MSH|^~\\&|BRAIN-TRIAGE|AI|RIS|HOSPITAL|{now}||ORU^R01|{control_id}|P|2.5",
        f"PID|1||{patient_id or ''}||{patient_name or ''}",
        f"OBR|1||{accession_number or ''}|BRAINMRI^Brain MRI AI Triage|||{now}"
        f"|||||||||||||||||F",
        f"ZDS|{study_uid}^BRAIN-TRIAGE^Application^DICOM",
        f"OBX|1|TX|FINDINGS^AI Findings||{_escape(findings)}||||||F",
        f"OBX|2|TX|IMPRESSION^AI Impression||{_escape(impression)}||||||F",
        f"OBX|3|NM|URGENCY^Urgency Score||{urgency_score}|score|0-100|||F",
        f"OBX|4|ST|URGENCYLVL^Urgency Level||{urgency_level}||||||F",
    ]
    return "\r".join(segments)
