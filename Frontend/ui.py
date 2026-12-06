"""Shared look: colours, CSS, badges and cards matching the Figma design."""
from __future__ import annotations
import html
import streamlit as st

INK, MUTED, BLUE = "#0F172A", "#475569", "#1D4ED8"

TONES = {  # background, text
    "green": ("#DCFCE7", "#166534"), "blue": ("#DBEAFE", "#1E40AF"), "red": ("#FDE8E8", "#9B1C1C"),
    "amber": ("#FEF3C7", "#92400E"), "indigo": ("#E0E7FF", "#3730A3"), "orange": ("#FFEDD5", "#9A3412"),
    "gray": ("#F1F5F9", "#334155"), "solidred": ("#9B1C1C", "#FFFFFF"),
}
STATUS_TONE = {"Completed": "green", "In progress": "blue", "Failed": "red"}
SEV_TONE = {"Critical": "red", "Warning": "amber", "Info": "indigo"}
HEALTH_TONE = {"Healthy": "green", "Degraded": "amber", "Down": "red"}
PRIORITY_TONE = {"STAT": "solidred", "Urgent": "orange", "Routine": "gray"}
DOT = {"abnormal": "#EA580C", "normal": "#2563EB", "low": "#94A3B8"}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono&display=swap');
html, body, [class*="css"], .stMarkdown, .stButton button { font-family: Inter, system-ui, sans-serif; }
.stApp { background: #F5F6F8; }
.block-container { padding-top: 2rem; max-width: 1280px; }
header[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"], footer { display: none !important; }
[data-testid="stSidebar"] { background: #0F172A; min-width: 240px !important; max-width: 240px !important; }
[data-testid="stSidebarHeader"], [data-testid="stSidebarCollapseButton"] { display: none; }
[data-testid="stSidebarUserContent"] { padding: 24px 16px; }
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap: 4px; }
.brand { padding: 0 12px 20px; white-space: nowrap; }
[class*="st-key-nav_"], [class*="st-key-nav_"] [data-testid="stPageLink"], [class*="st-key-nav_"] [data-testid="stPageLink"] > div,
[class*="st-key-nav_"] a { width: 100% !important; max-width: 100% !important; } .brand .n { font-weight: 700; font-size: 16px; color: #FFF; } .brand .v { font-size: 12px; color: #94A3B8; }
[class*="st-key-nav_"] a { display: block; padding: 10px 12px !important; border-radius: 8px; background: transparent; }
[class*="st-key-nav_"] a:hover { background: #1E293B; }
[class*="st-key-nav_"] a p, [class*="st-key-nav_"] a span { color: #CBD5E1 !important; font-size: 14px; }
[class*="st-key-nav_on"] a { background: #1E293B; }
[class*="st-key-nav_on"] a p, [class*="st-key-nav_on"] a span { color: #FFF !important; font-weight: 600; }
a.rowlink { text-decoration: none; color: inherit; display: block; }
a.rowlink:hover { background: #F8FAFC; }
a.link { color: #1D4ED8; text-decoration: none; font-weight: 500; font-size: 14px; }
table.tbl { width: 100%; border-collapse: collapse; font-size: 14px; }
table.tbl th { text-align: left; font-size: 12px; font-weight: 600; color: #475569; text-transform: uppercase; letter-spacing: .04em;
               padding: 12px 10px; border-bottom: 1px solid #E2E8F0; }
table.tbl td { padding: 14px 10px; border-bottom: 1px solid #F1F5F9; vertical-align: middle; color: #0F172A; }
table.tbl tr:last-child td { border-bottom: 0; }
table.tbl, table.tbl th, table.tbl td { border-left: 0 !important; border-right: 0 !important; border-top: 0 !important; }
table.tbl th { background: transparent; }
button[data-variant="segmented_control"] { background: #FFF !important; border: 1px solid #CBD5E1 !important; color: #0F172A !important;
  border-radius: 999px !important; margin-right: 8px; padding: 6px 14px !important; }
button[data-variant="segmented_control"][aria-checked="true"] { background: #0F172A !important; border-color: #0F172A !important; }
button[data-variant="segmented_control"][aria-checked="true"] * { color: #FFF !important; }
[class*="st-key-card_"] { background: #FFF; border: 1px solid #E2E8F0 !important; border-radius: 12px !important; padding: 16px 20px !important; }
[class*="st-key-nav_"] [data-testid="stPageLink-NavLink"], .stPageLink > div { width: 100% !important; max-width: 100% !important; }
table.tbl tr.click { cursor: pointer; } table.tbl tr.click:hover td { background: #F8FAFC; }
table.tbl td a { color: inherit; text-decoration: none; }
.tblwrap { background: #FFF; border: 1px solid #E2E8F0; border-radius: 12px; overflow-x: auto; padding: 0 10px; }
/* Buttons: secondary = white outlined, primary = blue, keyed variants for success / danger */
.stButton button, .stLinkButton a { border-radius: 8px; min-height: 40px; font-weight: 500; }
.stButton button[kind="secondary"] { background: #FFF; border: 1px solid #CBD5E1; color: #0F172A; }
[class*="st-key-complete"] button { background: #15803D !important; border-color: #15803D !important; color: #FFF !important; font-weight: 600; }
[class*="st-key-purgeopen"] button { background: #FFF !important; border-color: #FCA5A5 !important; color: #9B1C1C !important; }
[class*="st-key-purgego"] button { background: #B91C1C !important; border-color: #B91C1C !important; color: #FFF !important; font-weight: 600; }
[class*="st-key-purgepanel"] { background: #FFF; border: 1px solid #FCA5A5; border-radius: 12px; padding: 18px 20px; }
div[data-testid="stSegmentedControl"] button, [data-testid="stButtonGroup"] button { border-radius: 999px !important; }
h1 { font-size: 26px !important; font-weight: 700 !important; color: #0F172A; padding-bottom: 0 !important; }
.sub { color: #475569; font-size: 14px; margin: -6px 0 18px; }
.badge { display: inline-block; padding: 3px 10px; border-radius: 6px; font-size: 12px; font-weight: 600; white-space: nowrap; }
.kpi { background: #FFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 16px 20px; height: 100%; }
.kpi .l { font-size: 13px; color: #475569; } .kpi .v { font-size: 30px; font-weight: 700; margin-top: 4px; }
.kpi .s { font-size: 12px; color: #64748B; margin-top: 2px; }
.card { background: #FFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 4px 20px; }
.row { font-size: 14px; display: flex; align-items: center; gap: 16px; padding: 12px 0; border-bottom: 1px solid #F1F5F9; }
.row:last-child { border-bottom: 0; }
.muted { color: #64748B; font-size: 12px; }
.t { font-weight: 600; font-size: 14px; color: #0F172A; } .d { font-size: 13px; color: #475569; }
.code { background: #0F172A; color: #E2E8F0; border-radius: 8px; padding: 14px 16px; font-family: 'JetBrains Mono', monospace;
        font-size: 12.5px; line-height: 1.7; white-space: pre; overflow-x: auto; }
.decision { background: #FFF7ED; border: 1px solid #FED7AA; border-radius: 8px; padding: 14px; margin-bottom: 12px; }
.track { height: 8px; border-radius: 999px; background: #E2E8F0; overflow: hidden; margin: 4px 0 12px; }
.track > div { height: 100%; }
.seg { display: flex; gap: 4px; } .seg span { flex: 1; height: 6px; border-radius: 3px; }
.stButton button[kind="primary"] { background: #1D4ED8; border-color: #1D4ED8; }
</style>
"""


def setup() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def esc(s) -> str:
    return html.escape(str(s))


def badge(label: str, tone: str) -> str:
    bg, fg = TONES.get(tone, TONES["gray"])
    return f'<span class="badge" style="background:{bg};color:{fg}">{esc(label)}</span>'


def header(title: str, sub: str, title_badge: str = "") -> None:
    st.markdown(f"<h1>{esc(title)} {title_badge}</h1><div class='sub'>{esc(sub)}</div>", unsafe_allow_html=True)


def kpis(items: list[tuple]) -> None:
    for col, item in zip(st.columns(len(items)), items):
        label, value, sub, *color = item
        c = color[0] if color else INK
        col.markdown(f"<div class='kpi'><div class='l'>{esc(label)}</div><div class='v' style='color:{c}'>{esc(value)}</div>"
                     f"<div class='s'>{esc(sub)}</div></div>", unsafe_allow_html=True)
    st.write("")


def stage_bar(stage: int, status: str) -> str:
    spans = []
    for i in range(5):
        c = "#E2E8F0"
        if i < stage - 1:
            c = "#16A34A"
        elif i == stage - 1:
            c = "#DC2626" if status == "Failed" else ("#2563EB" if status == "In progress" else "#16A34A")
        spans.append(f"<span style='background:{c}'></span>")
    return f"<div class='seg'>{''.join(spans)}</div>"


def track(pct: float, color: str) -> str:
    return f"<div class='track'><div style='width:{pct * 100:.0f}%;background:{color}'></div></div>"


def backend_banner() -> None:
    import data
    if data.last_error:
        st.warning(data.last_error)


def empty(text: str) -> str:
    return f"<div style='padding:28px 0;text-align:center;color:#64748B;font-size:14px'>{esc(text)}</div>"


def study_link(study_id: str) -> str:
    from urllib.parse import quote
    return f"task?study={quote(str(study_id))}"