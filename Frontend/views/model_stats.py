from datetime import datetime, timedelta, timezone

import altair as alt
import pandas as pd
import streamlit as st

import data
import ui

left, right = st.columns([3, 1.3], vertical_alignment="center")
with left:
    ui.header("Model decisions & statistics", "Computed from the studies the backend returns")
with right:
    rng = st.segmented_control("Range", ["24 hours", "7 days", "30 days"], default="7 days",
                               label_visibility="collapsed", key="range") or "7 days"

all_studies = data.get_studies()
ui.backend_banner()
days = {"24 hours": 1, "7 days": 7, "30 days": 30}[rng]
now = datetime.now().astimezone()
studies = [s for s in all_studies
           if s["received"] is None or s["received"].astimezone() >= now - timedelta(days=days)]

done = [s for s in studies if s["status"] == "Completed" and s.get("findings")]
failed = [s for s in studies if s["status"] == "Failed"]


def decision(s):
    if s.get("confidence") is not None and s["confidence"] < data.LOW_CONFIDENCE and max(s["findings"].values()) < data.THRESHOLD:
        return "Low confidence — manual review"
    return "Abnormal — flagged" if max(s["findings"].values()) >= data.THRESHOLD else "Normal — no acute finding"


dec = pd.Series([decision(s) for s in done], dtype="object")
n_done = len(done)
abn = int((dec == "Abnormal — flagged").sum())
low = int((dec == "Low confidence — manual review").sum())
pct = lambda x: f"{x / n_done:.1%}" if n_done else "—"  # noqa: E731

ui.kpis([
    ("Studies processed", n_done + len(failed), f"{len(failed)} failed"),
    ("Flagged abnormal", pct(abn), f"{abn} studies"),
    ("Agreement with radiologists", "—", "needs radiologist reads from completed items"),
    ("Sent to manual review", pct(low), f"confidence below {data.LOW_CONFIDENCE:.2f}"),
])

c1, c2 = st.columns([1, 1.7], gap="medium")
with c1:
    with st.container(border=True, key="card_model_stats_1"):
        st.markdown("<div class='t' style='font-size:16px'>Decision breakdown</div>", unsafe_allow_html=True)
        cats = [("Normal — no acute finding", "#2563EB"), ("Abnormal — flagged", "#EA580C"), ("Low confidence — manual review", "#94A3B8")]
        if not n_done:
            st.markdown(ui.empty("No completed studies in this range."), unsafe_allow_html=True)
        else:
            counts = {c: int((dec == c).sum()) for c, _ in cats}
            bar = "".join(f"<div style='width:{counts[c] / n_done * 100:.2f}%;background:{col}'></div>" for c, col in cats if counts[c])
            legend = "".join(
                f"<div style='display:flex;align-items:center;gap:10px;font-size:14px;margin-top:10px'>"
                f"<span style='width:12px;height:12px;border-radius:3px;background:{col}'></span><span style='flex:1'>{c}</span>"
                f"<b>{counts[c]:,}</b><span style='width:52px;text-align:right;color:#475569'>{counts[c] / n_done:.1%}</span></div>"
                for c, col in cats)
            st.markdown(f"<div style='display:flex;height:18px;border-radius:6px;overflow:hidden;gap:2px;margin:12px 0 4px'>{bar}</div>{legend}",
                        unsafe_allow_html=True)

with c2:
    with st.container(border=True, key="card_model_stats_2"):
        st.markdown("<div class='t' style='font-size:16px'>Studies per day</div>", unsafe_allow_html=True)
        dated = [(s["received"].date(), s["status"]) for s in studies if s["received"] and s["status"] != "In progress"]
        if not dated:
            st.markdown(ui.empty("No dated studies in this range."), unsafe_allow_html=True)
        else:
            df = pd.DataFrame(dated, columns=["day", "status"]).value_counts().reset_index(name="studies")
            df = df.sort_values("day")
            df["label"] = pd.to_datetime(df["day"]).dt.strftime("%a %d")
            chart = alt.Chart(df).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3, size=36).encode(
                x=alt.X("label:N", sort=list(dict.fromkeys(df["label"])), title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y("sum(studies):Q", title=None),
                color=alt.Color("status:N", scale=alt.Scale(domain=["Completed", "Failed"], range=["#2563EB", "#EA580C"]),
                                legend=alt.Legend(orient="top", title=None)),
                tooltip=["label:N", "status:N", "sum(studies):Q"],
            ).properties(height=220).configure_view(strokeWidth=0)
            st.altair_chart(chart, width="stretch")

# Performance by finding: flag counts come from the model; the rest needs radiologist ground truth.
names = sorted({k for s in done for k in s["findings"]})
flagged = {k: sum(s["findings"].get(k, 0) >= data.THRESHOLD for s in done) for k in names}
head = "".join(f"<th>{h}</th>" for h in ["Finding", "Flagged", "Confirmed", "Sensitivity", "Specificity", "Agreement"])
rows = "".join(f"<tr><td style='font-weight:500'>{ui.esc(k)}</td><td>{flagged[k]}</td>"
               + "<td style='color:#94A3B8'>—</td>" * 4 + "</tr>" for k in names)
rows = rows or f"<tr><td colspan='6'>{ui.empty('No model results yet.')}</td></tr>"
st.markdown("<div class='tblwrap' style='margin-top:16px'><div style='display:flex;justify-content:space-between;padding:16px 10px;"
            "border-bottom:1px solid #E2E8F0'><div class='t' style='font-size:16px'>Performance by finding</div>"
            "<div class='muted'>Confirmed, sensitivity, specificity and agreement fill in once completed worklist items carry the radiologist's read</div></div>"
            f"<table class='tbl'><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>", unsafe_allow_html=True)

# Recent decisions
recent = sorted(done, key=lambda s: s["received"].astimezone() if s["received"] else datetime.min.replace(tzinfo=timezone.utc),
                reverse=True)[:6]
items = "".join(
    f"<a class='rowlink' target='_self' href='{ui.study_link(s['id'])}'><div class='row'>"
    f"<span style='width:110px;font-weight:600;color:#1D4ED8'>{ui.esc(s['id'])}</span>"
    f"<span style='flex:1'>{ui.esc(decision(s).replace('flagged', max(s['findings'], key=s['findings'].get)))}</span>"
    f"<span style='width:90px;color:#475569'>conf {max(s['findings'].values()):.2f}</span>"
    f"<span style='width:200px;color:#475569'>Radiologist: pending</span></div></a>" for s in recent)
with st.container(border=True, key="card_model_stats_3"):
    st.markdown("<div class='t' style='font-size:16px'>Recent decisions</div>"
                + (items or ui.empty("No decisions yet.")), unsafe_allow_html=True)
