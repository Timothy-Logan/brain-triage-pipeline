"""Pipeline input check: bad images must be rejected loudly, good ones accepted."""

import numpy as np
import pytest

from app.services import demo, validation
from tests.conftest import DEMO_DIR, mri_dicom


def dicom_from(pixels, modality="MR"):
    return demo._pixels_to_dicom(pixels, demo._patient(), modality)


def problems(data):
    with pytest.raises(validation.InputCheckError) as exc:
        validation.check(data)
    return exc.value.problems


@pytest.mark.parametrize("cls", ["glioma", "meningioma", "pituitary", "notumor"])
def test_real_mri_passes(cls):
    validation.check(mri_dicom(cls))  # raises if rejected


def test_all_bundled_demo_images_pass():
    patient = demo._patient()
    for jpg in DEMO_DIR.rglob("*.jpg"):
        validation.check(demo._jpg_to_dicom(jpg, patient))


def test_jpg_instead_of_dicom_is_rejected():
    jpg = next((DEMO_DIR / "glioma").glob("*.jpg")).read_bytes()
    assert problems(jpg) == ["not a readable DICOM file (InvalidDicomError)"]


def test_empty_file_is_rejected():
    assert problems(b"") == ["empty file"]


def test_blank_image_is_rejected():
    assert "image is blank or uniform (no usable contrast)" in problems(dicom_from(np.zeros((512, 512), np.uint8)))


def test_wrong_modality_is_rejected():
    pixels = np.random.default_rng(0).integers(0, 255, (256, 256), dtype=np.uint8)
    assert "modality is 'CT', expected MR" in problems(dicom_from(pixels, "CT"))


def test_tiny_image_is_rejected():
    pixels = np.random.default_rng(0).integers(0, 255, (16, 16), dtype=np.uint8)
    assert "image size 16x16 px is outside 64-4096 px" in problems(dicom_from(pixels))


def test_every_problem_is_reported_not_just_the_first():
    found = problems(dicom_from(np.zeros((16, 16), np.uint8), "CT"))
    assert len(found) == 3  # modality + size + blank


def test_validate_endpoint_reports_why(client):
    resp = client.post("/demo/validate", content=dicom_from(np.zeros((512, 512), np.uint8)))
    assert resp.status_code == 422
    assert resp.json()["detail"] == {"input_check": "failed",
                                     "problems": ["image is blank or uniform (no usable contrast)"]}
    assert client.post("/demo/validate", content=mri_dicom()).json() == {"input_check": "passed"}
