"""
Seed the Healthcare API with Kaggle brain MRI JPGs.

For each image:
  1. Wrap the JPG as a DICOM Secondary Capture with a synthetic patient/accession
  2. Send an HL7 ORM^O01 order to the HL7v2 store
  3. STOW the DICOM to the DICOM store (triggers the Pub/Sub notification)
  4. Optionally notify a local backend directly (Pub/Sub can't push to localhost)

Ground-truth labels go to a local manifest CSV, never into the DICOM.

Usage:
  python tools/seed.py data/Testing --limit 10
  python tools/seed.py data/Testing --limit 10 --notify-local http://localhost:8000
  python tools/seed.py data/Testing --limit 5 --dry-run --out data/dicom
"""

import argparse
import base64
import csv
import io
import random
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import requests
from PIL import Image
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, SecondaryCaptureImageStorage, generate_uid

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app.config import settings  # noqa: E402
from app.services import healthcare  # noqa: E402

FIRST = ["ALEX", "SAM", "JORDAN", "TAYLOR", "CASEY", "RILEY", "MORGAN", "JAMIE", "AVERY", "QUINN"]
LAST = ["SMITH", "BROWN", "LEE", "MARTIN", "WILSON", "CLARK", "WALKER", "HALL", "YOUNG", "KING"]


def make_patient(n: int) -> dict:
    return {
        "patient_id": f"DEMO{n:06d}",
        "patient_name": f"{random.choice(LAST)}^{random.choice(FIRST)}",
        "birth_date": f"{random.randint(1940, 2005)}{random.randint(1, 12):02d}{random.randint(1, 28):02d}",
        "sex": random.choice(["M", "F"]),
        "accession": f"ACC{n:08d}",
        "study_uid": generate_uid(),
        "series_uid": generate_uid(),
        "instance_uid": generate_uid(),
    }


def jpg_to_dicom(jpg_path: Path, p: dict) -> bytes:
    pixels = np.asarray(Image.open(jpg_path).convert("L"), dtype=np.uint8)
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
    ds.Modality = "MR"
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


def build_orm(p: dict) -> str:
    now = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    order_id = uuid.uuid4().hex[:12].upper()
    return "\r".join(
        [
            f"MSH|^~\\&|SEED|DEMO|BRAIN-TRIAGE|AI|{now}||ORM^O01|{uuid.uuid4().hex[:20]}|P|2.5",
            f"PID|1||{p['patient_id']}||{p['patient_name']}||{p['birth_date']}|{p['sex']}",
            f"ORC|NW|{order_id}|||SC||||{now}",
            f"OBR|1|{order_id}|{p['accession']}|MRBRAIN^MRI Brain|||{now}",
            f"ZDS|{p['study_uid']}^BRAIN-TRIAGE^Application^DICOM",
        ]
    )


def notify_local(base_url: str, p: dict) -> None:
    path = (
        f"projects/{settings.gcp_project}/locations/{settings.gcp_location}"
        f"/datasets/{settings.healthcare_dataset}/dicomStores/{settings.dicom_store}"
        f"/dicomWeb/studies/{p['study_uid']}/series/{p['series_uid']}/instances/{p['instance_uid']}"
    )
    envelope = {"message": {"data": base64.b64encode(path.encode()).decode(), "messageId": "local"}}
    requests.post(f"{base_url.rstrip('/')}/pubsub/dicom", json=envelope, timeout=120).raise_for_status()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("input_dir", type=Path, help="e.g. data/Testing (class subfolders inside)")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--start", type=int, default=1, help="starting patient number")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--dry-run", action="store_true", help="convert only, no uploads")
    ap.add_argument("--out", type=Path, help="also write .dcm files here")
    ap.add_argument("--notify-local", help="backend URL to notify directly, e.g. http://localhost:8000")
    ap.add_argument("--manifest", type=Path, default=Path("data/manifest.csv"))
    args = ap.parse_args()

    random.seed(args.seed)
    jpgs = sorted(args.input_dir.rglob("*.jpg"))
    if not jpgs:
        sys.exit(f"No .jpg files under {args.input_dir}")
    random.shuffle(jpgs)  # mix classes
    jpgs = jpgs[: args.limit]

    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    new_manifest = not args.manifest.exists()
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)

    with args.manifest.open("a", newline="") as fh:
        writer = csv.writer(fh)
        if new_manifest:
            writer.writerow(["accession", "patient_id", "study_uid", "instance_uid", "true_label", "source_file"])

        for i, jpg in enumerate(jpgs, start=args.start):
            p = make_patient(i)
            dicom_bytes = jpg_to_dicom(jpg, p)
            label = jpg.parent.name

            if args.out:
                (args.out / f"{p['accession']}.dcm").write_bytes(dicom_bytes)

            if not args.dry_run:
                healthcare.create_hl7_message(build_orm(p))
                healthcare.store_instance(dicom_bytes)
                if args.notify_local:
                    notify_local(args.notify_local, p)

            writer.writerow([p["accession"], p["patient_id"], p["study_uid"], p["instance_uid"], label, jpg.name])
            print(f"{'[dry-run] ' if args.dry_run else ''}{p['accession']}  {label:<11} {jpg.name}")

    print(f"Done: {len(jpgs)} image(s). Manifest: {args.manifest}")


if __name__ == "__main__":
    main()
