"""Class demo + system internals. Synthetic data only."""
import pandas as pd
import streamlit as st

import data
import ui

LABELS = {"random": "Random", "glioma": "Glioma", "meningioma": "Meningioma",
          "notumor": "No tumor", "pituitary": "Pituitary"}

ui.header("Demo & system internals",
          "Send synthetic studies through the live pipeline and look inside every component. "
          "Class demo only: a real clinical system would never expose this view.",
          ui.badge("Demo", "indigo"))
ui.backend_banner()

# --------------------------------------------------------------------------- controls
with st.container(border=True, key="card_demo_controls"):
    st.markdown("<div class='t' style='font-size:17px'>Run a demo</div>"
                "<div class='d' style='margin-bottom:8px'>Each study is a held-out test image wrapped as DICOM with a "
                "made-up patient, sent with an HL7 order through the Google Healthcare API. The true label is kept "
                "separately and never reaches the model.</div>", unsafe_allow_html=True)
    c1, c2, c3, c4, c5 = st.columns([1.4, 1.6, 1, 1, 1], vertical_alignment="bottom")
    label = c1.selectbox("Tumor type", data.DEMO_CLASSES, format_func=LABELS.get)
    count = c2.slider("Studies", 1, 10, 1)
    if c3.button("Send", type="primary", width="stretch"):
        try:
            with st.spinner("Uploading to the Healthcare API…"):
                sent = data.demo_send(label, count)
            st.toast(f"Sent {len(sent)} stud{'y' if len(sent) == 1 else 'ies'}: "
                     + ", ".join(f"{s['accession']} ({LABELS[s['true_label']]})" for s in sent))
        except Exception as e:  # noqa: BLE001
            st.error(f"Send failed: {e}")
    if c4.button("Wake model", width="stretch", help="The model scales to zero when idle; the first call takes ~40 s."):
        with st.spinner("Waking the model (up to ~40 s on a cold start)…"):
            st.session_state.system = data.get_system()
        st.toast("Model is warm")
    if c5.button("Reset demo", key="purgeopen", width="stretch"):
        st.session_state.confirm_reset = True

    b1, b2, _ = st.columns([2.4, 1.2, 2.4], vertical_alignment="bottom")
    bad = b1.selectbox("Bad input (pipeline check)", list(data.BAD_INPUTS), format_func=data.BAD_INPUTS.get)
    if b2.button("Send bad input", width="stretch"):
        try:
            with st.spinner("Uploading…"):
                res = data.demo_send_bad(bad)
            st.toast(f"Sent {res['accession']}: {res['description']}. "
                     "The pipeline check should reject it; see Live tasks and Monitoring.")
        except Exception as e:  # noqa: BLE001
            st.error(f"Send failed: {e}")

    if st.session_state.get("confirm_reset"):
        with st.container(key="purgepanel"):
            t, a, b = st.columns([3, 1, 1], vertical_alignment="center")
            t.markdown("<div class='t' style='color:#7F1D1D'>Clear all studies, results, worklist and demo labels?</div>"
                       "<div class='d'>The DICOM and HL7 stores in Google Cloud are not touched.</div>",
                       unsafe_allow_html=True)
            if a.button("Cancel", width="stretch"):
                st.session_state.confirm_reset = False
                st.rerun()
            if b.button("Reset", key="purgego", width="stretch"):
                res = data.demo_reset()
                st.session_state.confirm_reset = False
                st.toast(f"Reset: {res['deleted_studies']} studies cleared")
                st.rerun()


# --------------------------------------------------------------------------- scoreboard
@st.fragment(run_every=4)
def scoreboard():
    res = data.demo_results()
    cases = res["cases"]
    waiting = sum(c["predicted"] is None for c in cases)
    acc = f"{res['accuracy']:.0%}" if res["accuracy"] is not None else "—"
    ui.kpis([
        ("Demo studies sent", len(cases), f"{waiting} waiting for the model", ui.BLUE),
        ("Scored", res["scored"], "model result received"),
        ("Correct", res["correct"], "prediction matches true label", "#166534"),
        ("Live accuracy", acc, "this demo session", "#166534" if (res["accuracy"] or 0) >= 0.8 else "#9A3412"),
    ])
    with st.container(border=True, key="card_demo_scoreboard"):
        st.markdown("<div class='t' style='font-size:17px'>Scoreboard</div>", unsafe_allow_html=True)
        if not cases:
            st.markdown(ui.empty("No demo studies yet. Send one above."), unsafe_allow_html=True)
            return
        rows = []
        for c in cases:
            if c["predicted"] is None:
                verdict = ui.badge("Waiting", "blue")
            elif c["correct"]:
                verdict = ui.badge("✓ Correct", "green")
            else:
                verdict = ui.badge("✗ Wrong", "red")
            sid = f"STU-{c['study_id']}" if c["study_id"] else None
            link = f"<a class='link' target='_self' href='{ui.study_link(sid)}'>{ui.esc(sid)}</a>" if sid else "—"
            conf = f"{c['confidence']:.2f}" if c["confidence"] is not None else "—"
            rows.append(f"<tr><td>{link}</td><td>{ui.esc(c['accession'])}</td><td>{LABELS[c['true_label']]}</td>"
                        f"<td>{LABELS.get(c['predicted'], '—') if c['predicted'] else '—'}</td><td>{conf}</td>"
                        f"<td>{verdict}</td><td class='muted'>{ui.esc(c['status'])}</td></tr>")
        head = "".join(f"<th>{h}</th>" for h in
                       ["Study", "Accession", "True label", "Model said", "Confidence", "Result", "Pipeline status"])
        st.markdown(f"<table class='tbl'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>",
                    unsafe_allow_html=True)


scoreboard()

# --------------------------------------------------------------------------- architecture
st.write("")
top_l, top_r = st.columns([3, 1], vertical_alignment="center")
top_l.markdown("<div class='t' style='font-size:20px'>Live architecture</div>", unsafe_allow_html=True)
if top_r.button("Refresh system status", width="stretch") or "system" not in st.session_state:
    with st.spinner("Checking every component…"):
        st.session_state.system = data.get_system()
sysinfo = st.session_state.get("system")

if not sysinfo:
    st.warning("Couldn't reach the backend's /demo/system endpoint.")
    st.stop()

comp = sysinfo["components"]
queue = sysinfo["queue"]


def node(title, sub, ok, detail=""):
    color = "#16A34A" if ok else ("#94A3B8" if ok is None else "#DC2626")
    return (f"<div style='flex:1;min-width:140px;background:#FFF;border:1px solid #E2E8F0;border-radius:12px;padding:12px 14px'>"
            f"<div style='display:flex;align-items:center;gap:8px'><span style='width:10px;height:10px;border-radius:50%;"
            f"background:{color};flex:none'></span><span class='t'>{ui.esc(title)}</span></div>"
            f"<div class='muted' style='margin-top:4px'>{ui.esc(sub)}</div>"
            f"<div class='d' style='margin-top:6px;font-size:12px'>{ui.esc(detail)}</div></div>")


def ms(c):
    return f"{c['ms']} ms" if c.get("ms") is not None else ""


arrow = "<div style='align-self:center;color:#94A3B8;font-size:20px;flex:none'>→</div>"
queue_ok = queue["pending_inference"] == 0 or queue["oldest_pending_minutes"] < 30
row1 = arrow.join([
    node("Demo sender", "JPG → DICOM + HL7 ORM", True, "backend /demo/send"),
    node("HL7v2 store", "Healthcare API · orders in", comp["hl7v2_store"]["ok"], ms(comp["hl7v2_store"])),
    node("DICOM store", "Healthcare API · images", comp["dicom_store"]["ok"], ms(comp["dicom_store"])),
    node("Pub/Sub", "dicom-new-instance → push", queue_ok, f"{queue['pending_inference']} awaiting model"),
])
row2 = arrow.join([
    node("Backend", "FastAPI on Cloud Run", True, "ingest · score · report"),
    node("Model", "MobileNetV2 on Cloud Run", comp["model"]["ok"],
         f"{ms(comp['model'])}" + (" (cold start)" if (comp["model"].get("ms") or 0) > 10000 else "")),
    node("Postgres", "VM · private network", comp["postgres"]["ok"], ms(comp["postgres"])),
    node("HL7 ORU → worklist", "result back to HL7v2 store", comp["hl7v2_store"]["ok"], "radiologist queue"),
])
st.markdown(f"<div style='display:flex;gap:8px;flex-wrap:wrap;margin:8px 0'>{row1}</div>"
            f"<div style='text-align:center;color:#94A3B8;font-size:20px;margin:-2px 0'>↓</div>"
            f"<div style='display:flex;gap:8px;flex-wrap:wrap;margin:8px 0 16px'>{row2}</div>", unsafe_allow_html=True)

t = sysinfo["timing_last_24h_seconds"]


def sec(v):
    return f"{v:.1f} s" if v is not None else "—"


ui.kpis([
    ("Notification → ingest", sec(t["notification_to_ingest"]), "Pub/Sub delivery + DICOM fetch"),
    ("Model inference", sec(t["model_latency"]), "avg per image"),
    ("Ingest → worklist", sec(t["ingest_to_worklist"]), "inference + report + HL7"),
    ("End to end", sec(t["end_to_end"]), "upload → radiologist queue", ui.BLUE),
])

# --------------------------------------------------------------------------- database
with st.container(border=True, key="card_demo_db"):
    db = sysinfo["database"]
    st.markdown(f"<div class='t' style='font-size:17px'>Database</div>"
                f"<div class='muted' style='margin-bottom:8px'>PostgreSQL on the e2-micro VM · {ui.esc(db['size'])} · "
                f"read-only snapshot, image bytes hidden</div>", unsafe_allow_html=True)
    tabs = st.tabs([f"{name} · {info['count']}" for name, info in db["tables"].items()])
    for tab, (name, info) in zip(tabs, db["tables"].items()):
        with tab:
            if info["latest"]:
                st.dataframe(pd.DataFrame(info["latest"]), hide_index=True, width="stretch")
            else:
                st.markdown(ui.empty(f"{name} is empty."), unsafe_allow_html=True)

# --------------------------------------------------------------------------- study inspector
with st.container(border=True, key="card_demo_inspect"):
    st.markdown("<div class='t' style='font-size:17px'>Study inspector</div>"
                "<div class='muted' style='margin-bottom:8px'>The raw DICOM header and the HL7 messages in and out</div>",
                unsafe_allow_html=True)
    studies = data.get_studies()
    if not studies:
        st.markdown(ui.empty("No studies yet."), unsafe_allow_html=True)
    else:
        choice = st.selectbox("Study", [s["id"] for s in studies],
                              format_func=lambda i: next(f"{s['id']} · {s['accession']} · {s['result']}"
                                                         for s in studies if s["id"] == i))
        d_tab, h_tab = st.tabs(["DICOM header", "HL7 order → result"])
        with d_tab:
            tags = data.get_dicom_tags(choice)
            if tags:
                st.dataframe(pd.DataFrame(tags), hide_index=True, width="stretch", height=420)
            else:
                st.markdown(ui.empty("Couldn't load the DICOM header."), unsafe_allow_html=True)
        with h_tab:
            pair = data.get_hl7_pair(choice)
            o1, o2 = st.columns(2)
            o1.markdown("<div class='t' style='margin-bottom:6px'>Incoming order (ORM^O01)</div>", unsafe_allow_html=True)
            o1.markdown(f"<div class='code'>{ui.esc(pair['orm'])}</div>" if pair.get("orm")
                        else ui.empty("No matching ORM in the HL7v2 store."), unsafe_allow_html=True)
            o2.markdown("<div class='t' style='margin-bottom:6px'>Outgoing result (ORU^R01)</div>", unsafe_allow_html=True)
            o2.markdown(f"<div class='code'>{ui.esc(pair['oru'])}</div>" if pair.get("oru")
                        else ui.empty("No result yet."), unsafe_allow_html=True)

with st.expander("GCP resources"):
    st.json(sysinfo["resources"])
