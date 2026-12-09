"""
In-class demo: generate studies from bundled test images and track accuracy.

Demo images live in backend/demo_images/<class>/*.jpg (Kaggle *Testing* split,
never seen during training). The true label goes only into demo_cases; the
DICOM and HL7 carry nothing that reveals it.
"""

import io
import random
import uuid
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, SecondaryCaptureImageStorage, generate_uid
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import DemoCase, Inference, Study
from app.services import healthcare

DEMO_DIR = Path(__file__).resolve().parents[2] / "demo_images"
CLASSES = ("glioma", "meningioma", "notumor", "pituitary")

FIRST = ["ALEX", "SAM", "JORDAN", "TAYLOR", "CASEY", "RILEY", "MORGAN", "JAMIE", "AVERY", "QUINN"]
LAST = ["SMITH", "BROWN", "LEE", "MARTIN", "WILSON", "CLARK", "WALKER", "HALL", "YOUNG", "KING"]


def available() -> dict[str, int]:
    return {c: len(list((DEMO_DIR / c).glob("*.jpg"))) for c in CLASSES}


def _patient() -> dict:
    tag = uuid.uuid4().hex[:8].upper()
    return {
        "patient_id": f"DEMO-{tag}",
        "patient_name": f"{random.choice(LAST)}^{random.choice(FIRST)}",
        "birth_date": f"{random.randint(1940, 2005)}{random.randint(1, 12):02d}{random.randint(1, 28):02d}",
        "sex": random.choice(["M", "F"]),
        "accession": f"DEMO{tag}",
        "study_uid": generate_uid(),
        "series_uid": generate_uid(),
        "instance_uid": generate_uid(),
    }


def _jpg_to_dicom(jpg: Path, p: dict) -> bytes:
    return _pixels_to_dicom(np.asarray(Image.open(jpg).convert("L"), dtype=np.uint8), p)


def _pixels_to_dicom(pixels: np.ndarray, p: dict, modality: str = "MR") -> bytes:
    now = datetime.now(timezone.utc)

    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = SecondaryCaptureImageStorage
    meta.MediaStorageSOPInstanceUID = p["instance_uid"]
    meta.TransferSyntaxUID = ExplicitVRLittleEndian

    ds = Dataset()
    ds.file_meta = meta
    ds.SOPClassUID = SecondaryCaptureImageStorage
    ds.SOPInstanceUID = p["instance_uid"]
    ds.StudyInstanceUID = p["study_uid"]
    ds.SeriesInstanceUID = p["series_uid"]
    ds.PatientID = p["patient_id"]
    ds.PatientName = p["patient_name"]
    ds.PatientBirthDate = p["birth_date"]
    ds.PatientSex = p["sex"]
    ds.AccessionNumber = p["accession"]
    ds.Modality = modality
    ds.ConversionType = "WSD"
    ds.StudyDescription = "MRI BRAIN"
    ds.SeriesDescription = "AXIAL T1 (converted)"
    ds.StudyDate = ds.SeriesDate = ds.ContentDate = now.strftime("%Y%m%d")
    ds.StudyTime = ds.SeriesTime = ds.ContentTime = now.strftime("%H%M%S")
    ds.StudyID = "1"
    ds.SeriesNumber = 1
    ds.InstanceNumber = 1
    ds.Rows, ds.Columns = pixels.shape
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.BitsAllocated = 8
    ds.BitsStored = 8
    ds.HighBit = 7
    ds.PixelRepresentation = 0
    ds.PixelData = pixels.tobytes()

    buf = io.BytesIO()
    ds.save_as(buf, enforce_file_format=True)
    return buf.getvalue()


def _orm(p: dict) -> str:
    now = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    order_id = uuid.uuid4().hex[:12].upper()
    return "\r".join(
        [
            f"MSH|^~\\&|DEMO|CLASSROOM|BRAIN-TRIAGE|AI|{now}||ORM^O01|{uuid.uuid4().hex[:20]}|P|2.5",
            f"PID|1||{p['patient_id']}||{p['patient_name']}||{p['birth_date']}|{p['sex']}",
            f"ORC|NW|{order_id}|||SC||||{now}",
            f"OBR|1|{order_id}|{p['accession']}|MRBRAIN^MRI Brain|||{now}",
            f"ZDS|{p['study_uid']}^BRAIN-TRIAGE^Application^DICOM",
        ]
    )


def send(db: Session, label: str = "random", count: int = 1) -> list[dict]:
    """Send `count` demo studies of `label` (a class name or 'random')."""
    if label != "random" and label not in CLASSES:
        raise ValueError(f"label must be one of {CLASSES} or 'random'")

    sent = []
    for _ in range(count):
        cls = random.choice(CLASSES) if label == "random" else label
        jpg = random.choice(sorted((DEMO_DIR / cls).glob("*.jpg")))
        p = _patient()

        healthcare.create_hl7_message(_orm(p))
        healthcare.store_instance(_jpg_to_dicom(jpg, p))  # triggers Pub/Sub -> ingest -> model

        db.add(DemoCase(accession_number=p["accession"], true_label=cls, source_file=jpg.name))
        db.commit()
        sent.append({"accession": p["accession"], "patient": p["patient_name"], "true_label": cls})
    return sent


BAD_INPUTS = {
    "blank": "all-black image (scanner or export fault)",
    "wrong_modality": "CT scan sent to the MRI pipeline",
    "too_small": "16 x 16 px thumbnail instead of a full slice",
}


def send_bad(kind: str) -> dict:
    """Send a deliberately bad study to show the pipeline check rejecting it."""
    if kind not in BAD_INPUTS:
        raise ValueError(f"kind must be one of {list(BAD_INPUTS)}")
    p = _patient()
    jpg = random.choice(sorted((DEMO_DIR / "notumor").glob("*.jpg")))
    modality = "MR"
    if kind == "blank":
        pixels = np.zeros((512, 512), dtype=np.uint8)
    elif kind == "wrong_modality":
        pixels = np.asarray(Image.open(jpg).convert("L"), dtype=np.uint8)
        modality = "CT"
    else:
        pixels = np.asarray(Image.open(jpg).convert("L").resize((16, 16)), dtype=np.uint8)

    healthcare.create_hl7_message(_orm(p))
    healthcare.store_instance(_pixels_to_dicom(pixels, p, modality))
    return {"accession": p["accession"], "patient": p["patient_name"], "kind": kind, "description": BAD_INPUTS[kind]}


def results(db: Session, limit: int = 100) -> dict:
    rows = db.execute(
        select(DemoCase, Study, Inference)
        .outerjoin(Study, Study.accession_number == DemoCase.accession_number)
        .outerjoin(Inference, Inference.study_id == Study.id)
        .order_by(DemoCase.sent_at.desc())
        .limit(min(limit, 500))
    ).all()

    cases, scored, correct = [], 0, 0
    for case, study, inf in rows:
        predicted = inf.predicted_class if inf else None
        is_correct = None if predicted is None else predicted == case.true_label
        if is_correct is not None:
            scored += 1
            correct += int(is_correct)
        cases.append(
            {
                "accession": case.accession_number,
                "study_id": study.id if study else None,
                "true_label": case.true_label,
                "predicted": predicted,
                "confidence": inf.confidence if inf else None,
                "correct": is_correct,
                "status": study.status.value if study else "sent",
                "sent_at": case.sent_at,
            }
        )
    return {
        "scored": scored,
        "correct": correct,
        "accuracy": round(correct / scored, 4) if scored else None,
        "cases": cases,
    }


def reset(db: Session) -> dict:
    """Clear studies, results, worklist and demo labels (DICOM/HL7 stores are untouched)."""
    studies = db.scalar(select(func.count(Study.id)))
    db.execute(delete(Study))  # cascades to inferences, reports, worklist
    db.execute(delete(DemoCase))
    db.commit()
    return {"deleted_studies": studies}
