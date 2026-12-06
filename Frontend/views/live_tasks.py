import streamlit as st

import data
import ui

left, right = st.columns([2.6, 2], vertical_alignment="center")
with left:
    ui.header("Live tasks", "Every brain MRI study moving through the model is a task. Click one to see its image, "
              "HL7 report and result.", ui.badge("● Live", "green"))
with right:
    b1, b2 = st.columns(2)
    if b1.button("Purge studies…", key="purgeopen", width="stretch"):
        st.session_state.purge_open = not st.session_state.get("purge_open", False)
    if b2.button("Open radiologist worklist", type="primary", width="stretch"):
        st.switch_page("views/worklist.py")

if st.session_state.get("purge_open"):
    with st.container(key="purgepanel"):
        t, s, c1, c2 = st.columns([3.2, 1.2, 0.7, 0.7], vertical_alignment="center")
        t.markdown("<div class='t' style='color:#7F1D1D;font-size:15px'>Purge studies (admin only)</div>"
                   "<div class='d'>Permanently deletes studies, images and results older than the chosen age. "
                   "Calls POST /studies/purge. This can't be undone.</div>", unsafe_allow_html=True)
        days = s.selectbox("Older than", [7, 30, 90], index=1, format_func=lambda d: f"{d} days")
        if c1.button("Cancel", width="stretch"):
            st.session_state.purge_open = False
            st.rerun()
        if c2.button("Purge", key="purgego", width="stretch"):
            try:
                res = data.purge(days)
                st.session_state.purge_open = False
                st.toast(f"Purge done: {res}")
                st.rerun()
            except Exception as e:  # noqa: BLE001
                st.error(f"Purge failed: {e}")

with right:
    auto = st.toggle("Auto-refresh every 5 s", value=True)


@st.fragment(run_every=5 if auto else None)
def table():
    studies = data.get_studies()
    ui.backend_banner()
    counts = {k: sum(s["status"] == k for s in studies) for k in ("In progress", "Completed", "Failed")}
    f1, f2 = st.columns([1.3, 3], vertical_alignment="center")
    query = f1.text_input("Search", placeholder="Search study ID, accession, sequence", label_visibility="collapsed")
    status = f2.segmented_control("Status", ["All", "In progress", "Completed", "Failed"], default="All",
                                  format_func=lambda k: f"{k} · {len(studies) if k == 'All' else counts[k]}",
                                  label_visibility="collapsed", key="status_filter") or "All"
    q = (query or "").lower()
    shown = [s for s in studies if (status == "All" or s["status"] == status)
             and (not q or q in f"{s['id']} {s['accession']} {s['sequence']}".lower())]

    head = "".join(f"<th>{h}</th>" for h in
                   ["Study ID", "Accession", "Sequence", "Received", "Pipeline stage", "Status", "Result"])
    rows = []
    for s in shown:
        href = ui.study_link(s["id"])
        n = max(min(s["stage"], 5), 1)
        stage_txt = (f"Failed at: {data.STAGES[n - 1]}" if s["status"] == "Failed"
                     else "Done · On worklist" if s["status"] == "Completed" else f"Now: {data.STAGES[n - 1]}")
        cells = [
            f"<span style='color:#1D4ED8;font-weight:600'>{ui.esc(s['id'])}</span>",
            f"<span style='color:#334155'>{ui.esc(s['accession'])}</span>",
            ui.esc(s["sequence"]),
            f"<span style='color:#475569'>{ui.esc(s['received_str'])}</span>",
            f"<div style='min-width:200px'>{ui.stage_bar(n, s['status'])}<div class='muted' style='margin-top:6px'>{stage_txt}</div></div>",
            ui.badge(s["status"], ui.STATUS_TONE[s["status"]]),
            f"<span style='font-size:13px;color:#334155'>{ui.esc(s['result'])}</span>",
        ]
        rows.append("<tr class='click'>" + "".join(f"<td><a target='_self' href='{href}'>{c}</a></td>" for c in cells) + "</tr>")
    body = "".join(rows) or f"<tr><td colspan='7'>{ui.empty('No studies yet. They appear here as DICOM notifications arrive.')}</td></tr>"
    st.markdown(f"<div class='tblwrap'><table class='tbl'><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>",
                unsafe_allow_html=True)
table()
st.markdown("<div class='muted' style='margin-top:12px'>Stages: DICOM notification (/pubsub/dicom) → Image ready → "
            "Inference → HL7 report built → On worklist</div>", unsafe_allow_html=True)