from datetime import datetime, timedelta, timezone

import altair as alt
import pandas as pd
import streamlit as st

import data
import ui

CLASSES = ["glioma", "meningioma", "pituitary", "notumor"]
NAMES = {"glioma": "Glioma", "meningioma": "Meningioma", "pituitary": "Pituitary tumor", "notumor": "No tumor"}

left, right = st.columns([3, 1.3], vertical_alignment="center")
with left:
    ui.header("Model decisions & statistics", "Computed from the studies the backend returns. "
              "Radiologist sign-offs are used as ground truth.")
with right:
    rng = st.segmented_control("Range", ["24 hours", "7 days", "30 days"], default="7 days",
                               label_visibility="collapsed", key="range") or "7 days"

all_studies = data.get_studies()
ui.backend_banner()
days = {"24 hours": 1, "7 days": 7, "30 days": 30}[rng]
now = datetime.now().astimezone()
studies = [s for s in all_studies
           if s["received"] is None or s["received"].astimezone() >= now - timedelta(days=days)]

done = [s for s in studies if s["status"] == "Completed" and s.get("findings") is not None]
failed = [s for s in studies if s["status"] == "Failed"]
reviewed = [s for s in done if s.get("radiologist_label")]


def decision(s):
    top = max(s["findings"].values()) if s["findings"] else 0.0
    if s.get("confidence") is not None and s["confidence"] < data.LOW_CONFIDENCE and top < data.THRESHOLD:
        return "Low confidence — manual review"
    return "Abnormal — flagged" if top >= data.THRESHOLD else "Normal — no acute finding"


dec = pd.Series([decision(s) for s in done], dtype="object")
n_done = len(done)
abn = int((dec == "Abnormal — flagged").sum())
low = int((dec == "Low confidence — manual review").sum())
pct = lambda x, n: f"{x / n:.1%}" if n else "—"  # noqa: E731
agree = sum(s["predicted_class"] == s["radiologist_label"] for s in reviewed)

ui.kpis([
    ("Studies processed", n_done + len(failed), f"{len(failed)} failed"),
    ("Flagged abnormal", pct(abn, n_done), f"{abn} studies"),
    ("Agreement with radiologists", pct(agree, len(reviewed)),
     f"{agree} of {len(reviewed)} signed-off studies" if reviewed else "no sign-offs yet", "#166534"),
    ("Sent to manual review", pct(low, n_done), f"confidence below {data.LOW_CONFIDENCE:.2f}"),
])

c1, c2 = st.columns([1, 1.7], gap="medium")
with c1:
    with st.container(border=True, key="card_model_stats_1"):
        st.markdown("<div class='t' style='font-size:16px'>Decision breakdown</div>", unsafe_allow_html=True)
        cats = [("Normal — no acute finding", "#2563EB"), ("Abnormal — flagged", "#EA580C"),
                ("Low confidence — manual review", "#94A3B8")]
        if not n_done:
            st.markdown(ui.empty("No completed studies in this range."), unsafe_allow_html=True)
        else:
            counts = {c: int((dec == c).sum()) for c, _ in cats}
            bar = "".join(f"<div style='width:{counts[c] / n_done * 100:.2f}%;background:{col}'></div>"
                          for c, col in cats if counts[c])
            legend = "".join(
                f"<div style='display:flex;align-items:center;gap:10px;font-size:14px;margin-top:10px'>"
                f"<span style='width:12px;height:12px;border-radius:3px;background:{col}'></span><span style='flex:1'>{c}</span>"
                f"<b>{counts[c]:,}</b><span style='width:52px;text-align:right;color:#475569'>{counts[c] / n_done:.1%}</span></div>"
                for c, col in cats)
            st.markdown(f"<div style='display:flex;height:18px;border-radius:6px;overflow:hidden;gap:2px;margin:12px 0 4px'>"
                        f"{bar}</div>{legend}", unsafe_allow_html=True)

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

# --------------------------------------------------------------------------- performance by finding
rows = []
for c in CLASSES:
    flagged = sum(s["predicted_class"] == c for s in done)
    tp = sum(s["predicted_class"] == c and s["radiologist_label"] == c for s in reviewed)
    fn = sum(s["predicted_class"] != c and s["radiologist_label"] == c for s in reviewed)
    fp = sum(s["predicted_class"] == c and s["radiologist_label"] != c for s in reviewed)
    tn = sum(s["predicted_class"] != c and s["radiologist_label"] != c for s in reviewed)
    sens = pct(tp, tp + fn)
    spec = pct(tn, tn + fp)
    ppv = pct(tp, tp + fp)
    dash = lambda v: v if v != "—" else "<span style='color:#94A3B8'>—</span>"  # noqa: E731
    rows.append(f"<tr><td style='font-weight:500'>{NAMES[c]}</td><td>{flagged}</td><td>{tp}</td>"
                f"<td>{dash(sens)}</td><td>{dash(spec)}</td><td>{dash(ppv)}</td></tr>")
head = "".join(f"<th>{h}</th>" for h in ["Finding", "AI flagged", "Confirmed", "Sensitivity", "Specificity", "PPV"])
body = "".join(rows) if done else f"<tr><td colspan='6'>{ui.empty('No model results yet.')}</td></tr>"
st.markdown("<div class='tblwrap' style='margin-top:16px'><div style='display:flex;justify-content:space-between;padding:16px 10px;"
            "border-bottom:1px solid #E2E8F0'><div class='t' style='font-size:16px'>Performance by finding</div>"
            f"<div class='muted'>Based on {len(reviewed)} radiologist sign-off{'s' if len(reviewed) != 1 else ''} · "
            "PPV = how often the AI's call was right</div></div>"
            f"<table class='tbl'><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>", unsafe_allow_html=True)

# --------------------------------------------------------------------------- confusion matrix
with st.container(border=True, key="card_model_stats_cm"):
    st.markdown("<div class='t' style='font-size:16px'>AI vs radiologist</div>"
                "<div class='muted' style='margin-bottom:10px'>Rows: what the AI said · Columns: the radiologist's read · "
                "Diagonal = agreement</div>", unsafe_allow_html=True)
    if not reviewed:
        st.markdown(ui.empty("Sign off studies on the radiologist worklist to fill this in."), unsafe_allow_html=True)
    else:
        grid = {(a, r): 0 for a in CLASSES for r in CLASSES}
        for s in reviewed:
            if s["predicted_class"] in CLASSES and s["radiologist_label"] in CLASSES:
                grid[(s["predicted_class"], s["radiologist_label"])] += 1
        peak = max(grid.values()) or 1
        th = "<th></th>" + "".join(f"<th style='text-align:center'>{NAMES[r]}</th>" for r in CLASSES)
        trs = []
        for a in CLASSES:
            cells = []
            for r in CLASSES:
                n = grid[(a, r)]
                shade = n / peak
                bg = (f"rgba(22,163,74,{0.15 + 0.6 * shade:.2f})" if a == r else f"rgba(234,88,12,{0.15 + 0.6 * shade:.2f})") if n else "#F8FAFC"
                cells.append(f"<td style='text-align:center;font-weight:600;background:{bg}'>{n}</td>")
            trs.append(f"<tr><td style='font-weight:500'>{NAMES[a]}</td>{''.join(cells)}</tr>")
        st.markdown(f"<table class='tbl'><thead><tr>{th}</tr></thead><tbody>{''.join(trs)}</tbody></table>",
                    unsafe_allow_html=True)

# --------------------------------------------------------------------------- recent decisions
recent = sorted(done, key=lambda s: s["received"].astimezone() if s["received"] else datetime.min.replace(tzinfo=timezone.utc),
                reverse=True)[:6]


def rad(s):
    if not s.get("radiologist_label"):
        return "Radiologist: pending"
    mark = "✓" if s["radiologist_label"] == s["predicted_class"] else "✗"
    return f"Radiologist: {NAMES.get(s['radiologist_label'], s['radiologist_label'])} {mark}"


items = "".join(
    f"<a class='rowlink' target='_self' href='{ui.study_link(s['id'])}'><div class='row'>"
    f"<span style='width:110px;font-weight:600;color:#1D4ED8'>{ui.esc(s['id'])}</span>"
    f"<span style='flex:1'>AI: {ui.esc(NAMES.get(s['predicted_class'], s['predicted_class']))}</span>"
    f"<span style='width:90px;color:#475569'>conf {s['confidence']:.2f}</span>"
    f"<span style='width:240px;color:#475569'>{ui.esc(rad(s))}</span></div></a>" for s in recent)
with st.container(border=True, key="card_model_stats_3"):
    st.markdown("<div class='t' style='font-size:16px'>Recent decisions</div>"
                + (items or ui.empty("No decisions yet.")), unsafe_allow_html=True)
