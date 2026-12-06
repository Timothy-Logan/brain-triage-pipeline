from datetime import datetime

import streamlit as st

import data
import ui

studies = data.get_studies()
worklist = data.get_worklist()
alerts = data.get_alerts(studies, worklist)

left, right = st.columns([3, 1.2], vertical_alignment="center")
with left:
    ui.header("Monitoring", "Alerts built from failed studies and /health")
with right:
    if st.button("Open radiologist worklist", type="primary", width="stretch"):
        st.switch_page("views/worklist.py")
ui.backend_banner()

failed = [s for s in studies if s["status"] == "Failed"]
durations = [(s["completed"] - s["received"]).total_seconds() for s in studies
             if s["status"] == "Completed" and s["completed"] and s["received"]]
avg = f"{sum(durations) / len(durations):.0f} s" if durations else "—"
ui.kpis([
    ("Active alerts", len(alerts), f"{sum(a['sev'] == 'Critical' for a in alerts)} critical", "#9B1C1C"),
    ("Studies in progress", sum(s["status"] == "In progress" for s in studies), "ingested, awaiting result", ui.BLUE),
    ("Failed", len(failed), f"{len(failed) / len(studies):.1%} of {len(studies)} studies" if studies else "no studies yet"),
    ("Avg time to worklist", avg, "DICOM notification → worklist"),
])

main, side = st.columns([2.6, 1], gap="medium")
with main:
    with st.container(border=True, key="card_monitoring_1"):
        h, f = st.columns([1, 1.5], vertical_alignment="center")
        h.markdown("<div class='t' style='font-size:17px'>Active alerts</div>", unsafe_allow_html=True)
        sev = f.segmented_control("Severity", ["All", "Critical", "Warning", "Info"], default="All",
                                  label_visibility="collapsed", key="sev")
        shown = [a for a in alerts if sev in (None, "All") or a["sev"] == sev]
        if not shown:
            st.markdown(ui.empty("No active alerts."), unsafe_allow_html=True)
        rows = []
        for a in shown:
            link = (f"<a class='link' target='_self' href='{ui.study_link(a['study'])}' "
                    f"style='border:1px solid #CBD5E1;border-radius:8px;padding:8px 12px;color:#0F172A;white-space:nowrap'>View task</a>"
                    if a["study"] else "")
            rows.append(
                f"<div class='row'><div style='min-width:76px'>{ui.badge(a['sev'], ui.SEV_TONE[a['sev']])}</div>"
                f"<div style='flex:1'><div class='t'>{ui.esc(a['title'])}</div><div class='d'>{ui.esc(a['detail'])}</div></div>"
                f"<div class='muted' style='min-width:110px'>{ui.esc(a['source'])}<br>{ui.esc(a['time'])}</div>{link}</div>")
        st.markdown("".join(rows), unsafe_allow_html=True)

with side:
    with st.container(border=True, key="card_monitoring_2"):
        st.markdown("<div class='t' style='font-size:17px'>System health</div>", unsafe_allow_html=True)
        api_state, api_detail = data.get_health()
        latest = max((s["received"] for s in studies if s["received"]), default=None)
        if latest:
            mins = int((datetime.now(latest.tzinfo) - latest).total_seconds() // 60)
            ingest = ("Healthy" if mins < 15 else "Degraded", f"Last study {mins} min ago")
        else:
            ingest = ("Unknown", "No studies received yet")
        inf_fail = sum(s["status"] == "Failed" and s["stage"] == 3 for s in studies)
        img_fail = sum(s["status"] == "Failed" and s["stage"] == 2 for s in studies)
        open_items = [w for w in worklist if w["status"] == "open"]
        urgent_unclaimed = sum(not w["claimed_by"] and w["priority"] in {"STAT", "Urgent"} for w in open_items)
        health = [
            ("Backend API", api_detail, api_state),
            ("DICOM ingest (Pub/Sub)", ingest[1], ingest[0]),
            ("Inference", f"{inf_fail} failed studies", ("Degraded" if inf_fail else "Healthy") if studies else "Unknown"),
            ("Image store", f"{img_fail} images failed to load", ("Degraded" if img_fail else "Healthy") if studies else "Unknown"),
            ("Worklist", f"{urgent_unclaimed} unclaimed urgent items", ("Degraded" if urgent_unclaimed else "Healthy") if worklist else "Unknown"),
        ]
        st.markdown("".join(
            f"<div class='row' style='justify-content:space-between'><div><div class='t' style='font-weight:500'>{ui.esc(n)}</div>"
            f"<div class='muted'>{ui.esc(m)}</div></div>{ui.badge(s, ui.HEALTH_TONE.get(s, 'gray'))}</div>"
            for n, m, s in health), unsafe_allow_html=True)
        claimed = sum(bool(w["claimed_by"]) for w in open_items)
        st.markdown(f"<div class='d' style='margin-top:12px'>Worklist: claimed vs unclaimed</div>"
                    f"{ui.track(claimed / max(len(open_items), 1), ui.BLUE)}"
                    f"<div class='muted' style='margin-bottom:12px'>{claimed} claimed · {len(open_items) - claimed} unclaimed</div>",
                    unsafe_allow_html=True)
