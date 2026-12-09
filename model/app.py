"""
Brain MRI tumor classifier service.

POST /predict   body: raw DICOM bytes (application/dicom)
                returns: {predicted_class, probabilities, confidence, model_version}
GET  /health    200 once the model is loaded

Model: Keras MobileNetV2 from Notebook/finalproject_INFT410000.ipynb.
Preprocessing matches training: RGB, 150x150 bilinear resize, raw 0-255 pixels
(mobilenet_v2.preprocess_input is built into the model).
"""

import io
import logging
import os

import numpy as np
import pydicom
import tensorflow as tf
from fastapi import FastAPI, HTTPException, Request

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("model")

MODEL_PATH = os.getenv("MODEL_PATH", "/app/brain_tumor_mobilenetv2_model.keras")
MODEL_VERSION = os.getenv("MODEL_VERSION", "mobilenetv2-v1")
IMG_SIZE = (150, 150)
# Order from image_dataset_from_directory (alphabetical folder names) at training time
CLASSES = ("glioma", "meningioma", "notumor", "pituitary")

app = FastAPI(title="Brain MRI Model", version="0.1.0")
model: tf.keras.Model | None = None


@app.on_event("startup")
def load_model() -> None:
    global model
    log.info("Loading model from %s", MODEL_PATH)
    model = tf.keras.models.load_model(MODEL_PATH)
    # Warm-up so the first real request isn't slow
    model.predict(np.zeros((1, *IMG_SIZE, 3), dtype=np.float32), verbose=0)
    log.info("Model loaded: %s", MODEL_VERSION)


def preprocess(dicom_bytes: bytes) -> np.ndarray:
    ds = pydicom.dcmread(io.BytesIO(dicom_bytes))
    pixels = ds.pixel_array.astype(np.float32)

    # Rescale to 0-255 if not already 8-bit
    if pixels.max() > 255:
        pixels = (pixels - pixels.min()) / max(pixels.max() - pixels.min(), 1) * 255.0

    if pixels.ndim == 2:  # grayscale -> RGB
        pixels = np.stack([pixels] * 3, axis=-1)
    elif pixels.shape[-1] == 4:
        pixels = pixels[..., :3]

    resized = tf.image.resize(pixels, IMG_SIZE, method="bilinear")
    return tf.expand_dims(resized, 0).numpy()


@app.get("/health")
def health():
    if model is None:
        raise HTTPException(status_code=503, detail="model not loaded")
    return {"status": "ok", "model_version": MODEL_VERSION}


@app.post("/predict")
async def predict(request: Request):
    if model is None:
        raise HTTPException(status_code=503, detail="model not loaded")

    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="empty body, expected DICOM bytes")

    try:
        batch = preprocess(body)
    except Exception as exc:
        log.exception("Could not decode DICOM")
        raise HTTPException(status_code=422, detail=f"invalid DICOM: {exc}") from exc

    probs = model.predict(batch, verbose=0)[0]
    probabilities = {cls: round(float(p), 4) for cls, p in zip(CLASSES, probs)}
    predicted = max(probabilities, key=probabilities.get)

    return {
        "predicted_class": predicted,
        "probabilities": probabilities,
        "confidence": probabilities[predicted],
        "model_version": MODEL_VERSION,
    }
