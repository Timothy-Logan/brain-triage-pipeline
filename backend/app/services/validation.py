"""
Pipeline input check.

Runs on every image before it reaches the model. An image that fails is marked
`failed` with the reason, never scored, never put on the worklist, and shows up
as a critical alert in the UI. Guards against the "bad input silently scored"
failure mode: a blank export, the wrong modality, or a thumbnail would still get
a confident-looking prediction from the model.
"""

import io

import numpy as np
import pydicom

ALLOWED_MODALITIES = {"MR"}
MIN_SIDE, MAX_SIDE = 64, 4096   # pixels
MIN_CONTRAST = 2.0              # pixel std on a 0-255 scale; below this the image is blank


class InputCheckError(ValueError):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


def check(dicom_bytes: bytes) -> None:
    """Raise InputCheckError listing every problem found. Returns None if the image is OK."""
    if not dicom_bytes:
        raise InputCheckError(["empty file"])
    try:
        ds = pydicom.dcmread(io.BytesIO(dicom_bytes))
    except Exception as exc:
        raise InputCheckError([f"not a readable DICOM file ({exc.__class__.__name__})"]) from exc

    problems = []

    modality = str(getattr(ds, "Modality", "") or "")
    if modality not in ALLOWED_MODALITIES:
        problems.append(f"modality is '{modality or 'missing'}', expected {'/'.join(sorted(ALLOWED_MODALITIES))}")

    if "PixelData" not in ds:
        problems.append("no pixel data")
        raise InputCheckError(problems)

    try:
        pixels = ds.pixel_array
    except Exception as exc:
        problems.append(f"pixel data unreadable ({exc.__class__.__name__})")
        raise InputCheckError(problems) from exc

    if pixels.ndim == 3 and pixels.shape[-1] not in (3, 4):
        problems.append(f"multi-frame image ({pixels.shape[0]} frames), expected a single slice")
    elif pixels.ndim not in (2, 3):
        problems.append(f"unexpected pixel array shape {pixels.shape}")

    if pixels.ndim == 2:
        h, w = pixels.shape
    elif pixels.shape[-1] in (3, 4):  # colour
        h, w = pixels.shape[:2]
    else:  # frames, rows, cols
        h, w = pixels.shape[1:3]
    if not (MIN_SIDE <= h <= MAX_SIDE and MIN_SIDE <= w <= MAX_SIDE):
        problems.append(f"image size {w}x{h} px is outside {MIN_SIDE}-{MAX_SIDE} px")

    values = pixels.astype(np.float32)
    peak = float(values.max())
    contrast = float(values.std()) / peak * 255.0 if peak > 0 else 0.0
    if contrast < MIN_CONTRAST:
        problems.append("image is blank or uniform (no usable contrast)")

    if problems:
        raise InputCheckError(problems)
