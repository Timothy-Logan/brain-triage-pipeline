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


# ---------------------------------------------------------------------------- Explainability
# Occlusion sensitivity: hide one patch at a time and measure how much the
# predicted class's score drops. Uses pre-softmax logits so it still works when
# the model is ~100% confident.
from fastapi import Query, Response  # noqa: E402
from PIL import Image, ImageFilter  # noqa: E402

PATCH = int(os.getenv("OCCLUSION_PATCH", "30"))    # px at 150x150
STRIDE = int(os.getenv("OCCLUSION_STRIDE", "12"))  # -> 10x10 positions


def _parts():
    base = max((l for l in model.layers if isinstance(l, tf.keras.Model)), key=lambda m: len(m.layers))
    dense = [l for l in model.layers if isinstance(l, tf.keras.layers.Dense)][-1]
    return base, dense


def _logits(base, dense, raw_batch: np.ndarray) -> np.ndarray:
    x = tf.keras.applications.mobilenet_v2.preprocess_input(tf.convert_to_tensor(raw_batch))
    pooled = tf.reduce_mean(base(x, training=False), axis=(1, 2))
    return (tf.matmul(pooled, dense.kernel) + dense.bias).numpy()


def _jet(v: np.ndarray) -> np.ndarray:
    r = np.clip(1.5 - np.abs(4 * v - 3), 0, 1)
    g = np.clip(1.5 - np.abs(4 * v - 2), 0, 1)
    b = np.clip(1.5 - np.abs(4 * v - 1), 0, 1)
    return np.stack([r, g, b], axis=-1)


def explain_image(dicom_bytes: bytes, target: str | None = None, raw: bool = False) -> tuple[bytes, str]:
    ds = pydicom.dcmread(io.BytesIO(dicom_bytes))
    original = ds.pixel_array.astype(np.float32)
    if original.max() > 255:
        original = (original - original.min()) / max(original.max() - original.min(), 1) * 255.0
    if original.ndim == 3:
        original = original[..., :3].mean(axis=-1)
    h, w = original.shape

    image = preprocess(dicom_bytes)[0]  # (150, 150, 3), raw 0-255
    size = image.shape[0]
    base, dense = _parts()

    base_logits = _logits(base, dense, image[None])[0]
    idx = CLASSES.index(target) if target in CLASSES else int(np.argmax(base_logits))

    positions = [(y, x) for y in range(0, size - PATCH + 1, STRIDE) for x in range(0, size - PATCH + 1, STRIDE)]
    fill = float(image.mean())
    batch = np.repeat(image[None], len(positions), axis=0)
    for i, (y, x) in enumerate(positions):
        batch[i, y : y + PATCH, x : x + PATCH, :] = fill

    occluded = np.concatenate([_logits(base, dense, batch[i : i + 20]) for i in range(0, len(batch), 20)])
    drops = base_logits[idx] - occluded[:, idx]

    heat = np.zeros((size, size), np.float32)
    counts = np.zeros((size, size), np.float32)
    for d, (y, x) in zip(drops, positions):
        heat[y : y + PATCH, x : x + PATCH] += d
        counts[y : y + PATCH, x : x + PATCH] += 1
    heat = np.maximum(heat / np.maximum(counts, 1), 0)
    log.info("Occlusion %s: %d patches, max drop %.3f, base logit %.3f",
             CLASSES[idx], len(positions), float(drops.max()), float(base_logits[idx]))

    heat = heat / heat.max() if heat.max() > 0 else heat
    heat = np.asarray(Image.fromarray(np.uint8(heat * 255)).filter(ImageFilter.GaussianBlur(radius=STRIDE / 2)).resize((w, h), Image.BICUBIC), dtype=np.float32) / 255.0

    if raw:
        alpha = (heat * 0.6)[..., None]
    else:
        tissue = Image.fromarray(np.uint8((original > 20) * 255)).filter(ImageFilter.GaussianBlur(radius=max(w, h) / 60))
        heat = heat * (np.asarray(tissue, dtype=np.float32) / 255.0)
        alpha = (np.clip((heat - 0.35) / 0.65, 0, 1) * 0.6)[..., None]

    gray = np.stack([original / 255.0] * 3, axis=-1)
    blended = gray * (1 - alpha) + _jet(heat) * alpha
    buf = io.BytesIO()
    Image.fromarray(np.uint8(np.clip(blended, 0, 1) * 255)).save(buf, format="PNG")
    return buf.getvalue(), CLASSES[idx]


@app.post("/explain")
async def explain(request: Request, target: str | None = Query(default=None), raw: bool = Query(default=False)):
    """Occlusion-sensitivity heatmap over the image as PNG. target = class name (default: predicted)."""
    if model is None:
        raise HTTPException(status_code=503, detail="model not loaded")
    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="empty body, expected DICOM bytes")
    try:
        png, cls = explain_image(body, target, raw)
    except Exception as exc:
        log.exception("Explain failed")
        raise HTTPException(status_code=422, detail=f"explain failed: {exc}") from exc
    return Response(content=png, media_type="image/png", headers={"X-Explained-Class": cls})
