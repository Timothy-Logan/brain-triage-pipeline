# Model Card: Brain MRI Tumor Classifier (`mobilenetv2-v1`)

| | |
|---|---|
| **Model** | MobileNetV2 transfer-learning classifier, 4 classes |
| **Version** | `mobilenetv2-v1` (returned as `model_version` by `/predict` and `/health`) |
| **Artifact** | `model/brain_tumor_mobilenetv2_model.keras` (24.6 MB) |
| **Training code** | `Notebook/finalproject_INFT410000.ipynb` (Google Colab, TensorFlow/Keras) |
| **Serving code** | `model/app.py`, deployed as Cloud Run service `triage-model` |
| **Owner / sign-off** | Timothy Logan (Team Lead) |
| **Team** | Timothy Logan, Justin Williams, Khalfani Norman |
| **Course** | INFT 41000 Deploying Artificial Intelligence Systems, Durham College, Fall 2026 |
| **Last updated** | 2026-12-17 |

> **Not a diagnostic device.** Output is a preliminary triage aid only. Every study is read and signed off by a radiologist. All patient data used in this project is synthetic or from a public dataset.

## 1. Intended use

- **Primary use:** reorder a radiologist's brain MRI worklist so likely-urgent studies (especially suspected glioma) are read first, and draft a preliminary AI report plus an HL7 ORU^R01 result message.
- **Users:** radiologists and radiology operations staff, through the Streamlit worklist UI.
- **Decision role:** decision support only. The model changes *queue order*; it never finalizes a read. The radiologist records their own label at sign-off.

### Out of scope

- Autonomous diagnosis or any use without radiologist review
- Findings other than the four classes (stroke, hemorrhage, MS, etc.); these may be mislabelled as "no tumor"
- Full 3D clinical MRI series, pediatric imaging, or any scanner/site population the model has not been validated on
- Any real patient data until a privacy impact assessment and clinical validation are complete

## 2. Model details

| Item | Value |
|---|---|
| Base | MobileNetV2, ImageNet weights |
| Input | 150 × 150 × 3, raw 0–255 pixels (preprocessing built into the model) |
| Head | global average pooling → dropout 0.4 → dense softmax (4) |
| Classes (output order) | `glioma`, `meningioma`, `notumor`, `pituitary` |
| Augmentation (training only) | random horizontal/vertical flip, rotation ±15 %, zoom ±15 % |
| Training stage 1 | head only, base frozen, 10 epochs, LR 1e-3 (~78–82 % val. accuracy) |
| Training stage 2 | last 50 MobileNetV2 layers + head, epochs 11–25, LR 5e-5 |
| Optimizer / loss | Adam, sparse categorical cross-entropy, batch 32 |
| Serving | TensorFlow CPU on Cloud Run, 2 GiB, scale 0–1, startup CPU boost |

**Why MobileNetV2:** small and fast enough for CPU inference in a scale-to-zero serverless container, so there's no GPU cost.

## 3. Data

**Source:** [Brain Tumor MRI Dataset](https://www.kaggle.com/datasets/masoudnickparvar/brain-tumor-mri-dataset) (Masoud Nickparvar, Kaggle). Single 2D JPG slices in mixed orientations (axial, sagittal, coronal).

| Split | Images | Use |
|---|---|---|
| Training | 5,600 (4,480 train / 1,120 validation) | model training |
| Testing | 1,600 | final evaluation, and the only images sent through the pipeline |

- **Synthetic DICOM.** For the pipeline, each test JPG is wrapped as a DICOM Secondary Capture (8-bit grayscale, modality MR) with a randomly generated synthetic patient and a matching HL7 ORM order (`tools/seed.py`, demo sender).
- **No leakage.** True labels are kept only in a separate `demo_cases` table / `data/manifest.csv`, never in DICOM or HL7.
- **Missing metadata.** The dataset has no age, sex, ethnicity, scanner or site labels.

## 4. Evaluation

| Metric | Value |
|---|---|
| Test accuracy (1,600 held-out images) | **91.2 %** |
| Test loss | 0.485 |
| Final validation accuracy | 94.4 % |
| Pipeline validation run | 10 / 10 studies classified and ordered correctly by urgency |

**Main confusion:** glioma ↔ meningioma. In an early demo a glioma was called meningioma with 98 % confidence.

### Serving performance (Cloud Run, 2026-12-09, `docs/loadtest/`)

SLO: p95 ≤ 2,000 ms and error rate ≤ 1 %.

| Concurrent users | p95 latency | Error rate | Throughput | Meets SLO |
|---|---|---|---|---|
| 1 | 413 ms | 0.0 % | 2.7 req/s | yes |
| 5 | 1,031 ms | 0.0 % | 5.8 req/s | yes |
| 10 | 1,873 ms | 0.0 % | 5.9 req/s | yes |
| 20 | 2,997 ms (18:45 run) / 2,813 ms (19:08 run) | 0.0 % | 6.9 / 7.3 req/s | no |

Cold start after scale-to-zero is roughly 20–50 s.

## 5. Explainability and the shortcut-learning finding

Grad-CAM (too coarse at a 5 × 5 final feature map) and then occlusion sensitivity were built and tested. Occlusion maps showed the model often relies on the **skull outline, framing and image edges rather than the tumor**. The dataset was assembled from several sources and each class mostly comes from different hospitals/scanners, so the model has likely learned source-specific shortcuts.

**Consequences:**
- The 91.2 % test accuracy likely **overstates** performance on scans from a new hospital.
- The heatmap feature was **removed** (commit `97fae9c`), because a map pointing away from the tumor would mislead radiologists.
- This is a core reason every study stays under radiologist review and the system tracks agreement with radiologists.

## 6. Fairness

- **Per-class:** performance is tracked per tumor class (sensitivity, specificity, PPV and confusion matrix vs radiologist sign-offs on *Model decisions & statistics*, `Frontend/views/model_stats.py`). Target: no more than a 5-point accuracy gap between classes.
- **Subgroups:** age, sex, scanner and site parity **can't be measured**, because the public dataset has no such metadata. A subgroup audit with synthetic or IRB-approved metadata is required before any pilot.

## 7. Known limitations and risks

| Risk | Detail | Mitigation in this system |
|---|---|---|
| Shortcut learning | relies on skull/framing cues | radiologist reads every study; heatmap removed; documented |
| Overconfidence | often reports ~100 % confidence even when wrong | urgency uses the full probability vector, not just the top label; the low-confidence bump (+15 if confidence < 0.60) rarely triggers |
| Glioma ↔ meningioma confusion | glioma misread as meningioma ranks "high" instead of "critical" | still near the top of the queue; tracked in confusion matrix |
| Limited classes | other pathologies may be labelled "no tumor" | out-of-scope statement; radiologist review |
| Domain shift | 2D JPG slices, unknown scanners | input check (`validation.py`) rejects non-MR, blank, undersized or multi-frame images; not validated on clinical 3D series |
| Automation bias | sign-off form pre-fills the AI's answer | planned: hide AI label until the radiologist commits a read |

## 8. Monitoring and feedback

- Radiologist sign-offs are stored (`radiologist_label`, `radiologist_agrees`; migration `a61270c8ea4a_radiologist_feedback.py`) and used as ground truth for live agreement, sensitivity, specificity and confusion matrix.
- Every prediction is logged with `model_version` and `latency_ms` in `inferences`.
- **Drift trigger (planned):** review weekly predicted-class distribution; open a retraining review if it shifts more than 10 %, or if radiologist agreement drops noticeably.
- Operations: see [`runbook.md`](runbook.md).

## 9. Versioning and rollback

Every deploy is an immutable Cloud Run revision, and every prediction carries `model_version`. Rollback is a traffic switch with no rebuild: `tools/rollback.sh triage-model` (tested 2026-12-09: 6 s back, 5 s forward). A new model version needs owner sign-off, an updated model card, a fresh load test, and a decision-log entry.

## 10. Recommended next steps

1. Skull-strip and crop to the brain, and balance data sources across classes, before retraining.
2. Evaluate on images from a different source than training.
3. Calibrate confidence.
4. Run a subgroup audit with demographic/scanner metadata.
5. Reintroduce explainability only once maps focus on the tumor.
6. Export to ONNX/TFLite to cut image size and cold-start time.
