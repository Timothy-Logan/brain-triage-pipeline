"""End to end through the API: Pub/Sub push -> input check -> model -> report -> HL7 -> worklist -> sign-off."""

import numpy as np

from app.models import Study, StudyStatus, WorklistItem
from app.services import demo
from tests.conftest import pubsub_envelope


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_new_image_flows_to_worklist(client, db_session, fake_cloud):
    resp = client.post("/pubsub/dicom", json=pubsub_envelope())
    assert resp.status_code == 204

    study = db_session.query(Study).one()
    assert study.status == StudyStatus.reported
    assert study.accession_number == "ACC-TEST-1"
    assert study.inference.predicted_class == "meningioma"
    assert study.report.urgency_level == "high"
    assert study.report.hl7_message.startswith("MSH|^~\\&|BRAIN-TRIAGE")
    assert len(fake_cloud["hl7_sent"]) == 1  # ORU sent to the HL7v2 store
    assert db_session.query(WorklistItem).count() == 1


def test_duplicate_notification_is_idempotent(client, db_session, fake_cloud):
    client.post("/pubsub/dicom", json=pubsub_envelope())
    client.post("/pubsub/dicom", json=pubsub_envelope())  # Pub/Sub redelivery
    assert db_session.query(Study).count() == 1
    assert fake_cloud["model_calls"] == 1


def test_bad_image_is_stopped_before_the_model(client, db_session, fake_cloud):
    fake_cloud["image"] = demo._pixels_to_dicom(np.zeros((512, 512), np.uint8), demo._patient())
    resp = client.post("/pubsub/dicom", json=pubsub_envelope())

    assert resp.status_code == 204  # acked: retrying a bad image would never help
    study = db_session.query(Study).one()
    assert study.status == StudyStatus.failed
    assert study.error == "Input check failed: image is blank or uniform (no usable contrast)"
    assert fake_cloud["model_calls"] == 0
    assert db_session.query(WorklistItem).count() == 0
    # and it can't be forced through the model afterwards
    assert client.post(f"/studies/{study.id}/infer").status_code == 409


def test_model_failure_makes_pubsub_retry(client, db_session, fake_cloud, monkeypatch):
    from app.services import model_client

    def down(_):
        raise ConnectionError("model cold start")

    monkeypatch.setattr(model_client, "predict", down)
    assert client.post("/pubsub/dicom", json=pubsub_envelope()).status_code == 500
    assert db_session.query(Study).one().status == StudyStatus.received  # back in the queue


def test_worklist_is_sorted_by_urgency(client, fake_cloud):
    fake_cloud["prediction"] = {"glioma": 0.0, "meningioma": 0.0, "pituitary": 0.0, "notumor": 1.0}
    client.post("/pubsub/dicom", json=pubsub_envelope("1.1"))
    fake_cloud["prediction"] = {"glioma": 0.95, "meningioma": 0.05, "pituitary": 0.0, "notumor": 0.0}
    client.post("/pubsub/dicom", json=pubsub_envelope("1.2"))

    levels = [item["report"]["urgency_level"] for item in client.get("/worklist").json()]
    assert levels == ["critical", "low"]


def test_radiologist_claim_and_sign_off(client, fake_cloud):
    client.post("/pubsub/dicom", json=pubsub_envelope())
    item_id = client.get("/worklist").json()[0]["id"]

    # can't sign off without claiming first
    assert client.post(f"/worklist/{item_id}/complete", json={"radiologist": "dr.a"}).status_code == 409

    assert client.post(f"/worklist/{item_id}/claim", json={"radiologist": "dr.a"}).json()["status"] == "in_review"
    # someone else can't claim it now
    assert client.post(f"/worklist/{item_id}/claim", json={"radiologist": "dr.b"}).status_code == 409

    done = client.post(f"/worklist/{item_id}/complete",
                       json={"radiologist": "dr.a", "label": "glioma", "notes": "disagree"}).json()
    assert done["status"] == "completed"
    assert done["report"]["radiologist_label"] == "glioma"
    assert done["report"]["radiologist_agrees"] is False  # model said meningioma


def test_invalid_radiologist_label_is_rejected(client, fake_cloud):
    client.post("/pubsub/dicom", json=pubsub_envelope())
    item_id = client.get("/worklist").json()[0]["id"]
    client.post(f"/worklist/{item_id}/claim", json={"radiologist": "dr.a"})
    resp = client.post(f"/worklist/{item_id}/complete", json={"radiologist": "dr.a", "label": "cancer"})
    assert resp.status_code == 422
