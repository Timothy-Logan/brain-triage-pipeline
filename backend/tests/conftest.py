"""
Test setup: runs fully offline.

- Database: in-memory SQLite instead of the Postgres VM
- Google Healthcare API and the model service: replaced with fakes (monkeypatch)
"""

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401  (registers tables)
from app.db import Base, get_db
from app.main import app
from app.schemas import InferenceIn
from app.services import demo, healthcare, model_client

DEMO_DIR = Path(__file__).resolve().parents[1] / "demo_images"


@compiles(JSONB, "sqlite")
def _jsonb_on_sqlite(type_, compiler, **kw):
    return "JSON"


@pytest.fixture
def db_session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = Session()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def client(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def mri_dicom(cls: str = "meningioma") -> bytes:
    """A real demo MRI wrapped as DICOM with a synthetic patient."""
    jpg = sorted((DEMO_DIR / cls).glob("*.jpg"))[0]
    return demo._jpg_to_dicom(jpg, demo._patient())


def pubsub_envelope(instance: str = "1.2.3") -> dict:
    path = ("projects/p/locations/l/datasets/d/dicomStores/s/dicomWeb/"
            f"studies/1.2/series/1.2.1/instances/{instance}")
    return {"message": {"data": base64.b64encode(path.encode()).decode(), "messageId": "test"}}


@pytest.fixture
def fake_cloud(monkeypatch):
    """Fake Healthcare API + model. Returns a dict the test can inspect and tweak."""
    state = {"image": mri_dicom(), "hl7_sent": [], "model_calls": 0,
             "prediction": {"glioma": 0.10, "meningioma": 0.78, "pituitary": 0.07, "notumor": 0.05}}

    metadata = {
        "00080050": {"Value": ["ACC-TEST-1"]},
        "00100020": {"Value": ["PT-1"]},
        "00100010": {"Value": [{"Alphabetic": "DOE^JANE"}]},
        "00080060": {"Value": ["MR"]},
    }
    monkeypatch.setattr(healthcare, "instance_metadata", lambda ref: metadata)
    monkeypatch.setattr(healthcare, "retrieve_instance", lambda ref: state["image"])

    def create_hl7(msg):
        state["hl7_sent"].append(msg)
        return f"projects/test/messages/{len(state['hl7_sent'])}"

    monkeypatch.setattr(healthcare, "create_hl7_message", create_hl7)

    def predict(_bytes):
        state["model_calls"] += 1
        probs = state["prediction"]
        top = max(probs, key=probs.get)
        return InferenceIn(predicted_class=top, probabilities=probs, confidence=probs[top], model_version="test")

    monkeypatch.setattr(model_client, "enabled", lambda: True)
    monkeypatch.setattr(model_client, "predict", predict)
    return state
