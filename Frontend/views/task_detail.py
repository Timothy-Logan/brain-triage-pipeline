import io

import streamlit as st
from PIL import Image, ImageDraw

import data
import ui

study_id = st.query_params.get("study") or st.session_state.get("selected_study")
st.markdown("<a class='link' target='_self' href='tasks'>← Back to live tasks</a>", unsafe_allow_html=True)

if not study_id:
    ui.header("Task detail", "Pick a study from Live tasks to see its image, HL7 report and result.")
    st.stop()

st.session_state.selected_study = study_id
study = data.get_study(study_id)
if study is None:
    ui.header(study_id, "Study not found")
    ui.backend_banner()
    st.stop()

hl7 = data.hl7_for(study)
left, right = st.columns([2.2, 2], vertical_alignment="center")
with left:
    sub = f"Brain MRI · {study['sequence']} · Accession {study['accession']} · Received {study['received_str']}"
    ui.header(study["id"], sub, ui.badge(study["status"], ui.STATUS_TONE[study["status"]]))
with right:
    b1, b2, b3 = st.columns(3)
    if b1.button("Re-run inference", width="stretch"):
        try:
            data.run_inference(study["id"])
            st.toast("Inference started")
        except Exception as e:  # noqa: BLE001
            st.error(f"Re-run failed: {e}")
    b2.download_button("Download HL7", hl7 or "", file_name=f"{study['id']}.hl7", disabled=not hl7, width="stretch")
    if b3.button("Open in worklist", type="primary", width="stretch"):
        st.switch_page("views/worklist.py")

# Timeline
n = max(min(study["stage"], 5), 1)
cols = []
for i, name in enumerate(data.STAGES):
    if study["status"] == "Completed" or i < n - 1:
        color, when = "#16A34A", (study.get("stage_times") or {}).get(name, "Done")
    elif i == n - 1:
        color, when = ("#DC2626", "Error") if study["status"] == "Failed" else ("#2563EB", "Running…")
    else:
        color, when = "#E2E8F0", "Waiting"
    cols.append(f"<div style='flex:1'><div style='height:6px;border-radius:3px;background:{color}'></div>"
                f"<div class='t' style='font-size:13px;margin-top:10px'>{name}</div><div class='muted'>{ui.esc(when)}</div></div>")
st.markdown(f"<div class='card' style='display:flex;gap:12px;padding:18px 20px;margin-bottom:16px'>{''.join(cols)}</div>",
            unsafe_allow_html=True)

if study["status"] == "Failed":
    st.markdown(f"<div style='background:#FEF2F2;border:1px solid #FECACA;border-radius:12px;padding:14px 18px;"
                f"color:#7F1D1D;font-size:14px;margin-bottom:16px'><b>Failed at {data.STAGES[n - 1]}.</b> "
                f"{ui.esc(study.get('error') or 'Re-run inference, or read the study manually.')}</div>", unsafe_allow_html=True)

img_col, res_col = st.columns([1.9, 1], gap="medium")
with img_col:
    with st.container(border=True, key="card_task_detail_1"):
        h1, h2 = st.columns([1, 1], vertical_alignment="center")
        h1.markdown("<div class='t' style='font-size:16px'>Image</div>", unsafe_allow_html=True)
        overlay = h2.checkbox("Show AI heatmap", value=True, help="Regions that most changed the model's score when hidden (occlusion sensitivity). Shows what the model relied on, not a tumor outline.")
        raw = data.get_image_bytes(study["id"])
        if overlay and study.get("findings") is not None:
            with st.spinner("Computing heatmap…"):
                heat = data.get_heatmap(study["id"])
            if heat:
                raw = heat
        if raw:
            img = Image.open(io.BytesIO(raw)).convert("RGB")
            boxes = study.get("boxes") or []
            if overlay and boxes:  # expects [{"x":..,"y":..,"w":..,"h":..,"label":..}] in image pixels
                d = ImageDraw.Draw(img)
                for b in boxes:
                    d.rectangle([b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]], outline="#F59E0B", width=3)
                    d.text((b["x"], b["y"] - 14), str(b.get("label", "")), fill="#F59E0B")
            st.image(img, width="stretch")
        else:
            st.markdown("<div style='height:420px;background:#0B0F14;border-radius:8px;display:flex;align-items:center;"
                        "justify-content:center;color:#94A3B8;font-size:13px'>No image yet · GET /studies/{id}/image</div>",
                        unsafe_allow_html=True)
        st.markdown(f"<div class='muted'>Modality MR · Sequence {ui.esc(study['sequence'])}</div>", unsafe_allow_html=True)

with res_col:
    with st.container(border=True, key="card_task_detail_2"):
        st.markdown("<div class='t' style='font-size:16px;margin-bottom:12px'>Final result</div>", unsafe_allow_html=True)
        if study["status"] != "Completed" or not study.get("findings"):
            msg = "No result: inference failed. Re-run inference or read manually." if study["status"] == "Failed" \
                else "Waiting for inference…" if study["status"] == "In progress" else "No findings returned."
            st.markdown(f"<div style='padding:14px;border-radius:8px;background:#F8FAFC;border:1px dashed #CBD5E1;"
                        f"color:#475569;font-size:14px'>{msg}</div>", unsafe_allow_html=True)
        else:
            items = sorted(study["findings"].items(), key=lambda kv: -kv[1])
            top_name, top_score = items[0]
            flagged = top_score >= data.THRESHOLD
            title = f"Abnormal — {top_name} suspected" if flagged else "Normal — no acute finding"
            prio = "Urgent · flagged to top of worklist" if flagged else "Routine"
            html = (f"<div class='decision'><div style='font-size:12px;font-weight:600;color:#9A3412;letter-spacing:.04em'>MODEL DECISION</div>"
                    f"<div style='font-size:20px;font-weight:700;margin-top:4px'>{ui.esc(title)}</div>"
                    f"<div class='d' style='margin-top:4px'>Priority: {prio}</div></div>")
            for name, score in items:
                color = "#EA580C" if score >= data.THRESHOLD else "#94A3B8"
                html += (f"<div style='display:flex;justify-content:space-between;font-size:14px'><span>{ui.esc(name)}</span>"
                         f"<b>{score:.2f}</b></div>{ui.track(score, color)}")
            model = f"Model {ui.esc(study['model'])} · " if study.get("model") else ""
            html += f"<div class='muted' style='border-top:1px solid #F1F5F9;padding-top:12px'>{model}Threshold {data.THRESHOLD:.2f}</div>"
            st.markdown(html, unsafe_allow_html=True)

with st.container(border=True, key="card_task_detail_3"):
    st.markdown("<div style='display:flex;justify-content:space-between;align-items:center;margin-bottom:12px'>"
                "<div class='t' style='font-size:16px'>HL7 report (ORU^R01)</div>"
                f"<div class='muted'>{'From the study' if study.get('hl7') else 'Generated from the result'} · v2.5.1</div></div>",
                unsafe_allow_html=True)
    st.markdown(f"<div class='code'>{ui.esc(hl7)}</div>" if hl7 else ui.empty("No report yet: it's built once inference finishes."),
                unsafe_allow_html=True)
