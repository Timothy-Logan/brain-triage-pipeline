import streamlit as st

import data
import ui

left, right = st.columns([3, 1.3], vertical_alignment="center")
with left:
    ui.header("Radiologist worklist", "Brain MRI studies sorted by AI priority, then wait time. "
              "Claim a study to read it; release it to hand it back.")
with right:
    st.session_state.user = st.text_input("Signed in as", value=st.session_state.get("user", ""),
                                          placeholder="Your name")
    if st.button("Refresh", width="stretch"):
        st.rerun()

me = (st.session_state.user or "").strip()
items = data.get_worklist()
ui.backend_banner()
order = {"STAT": 0, "Urgent": 1, "Routine": 2}
items.sort(key=lambda w: (order.get(w["priority"], 3),))


def mine(w):
    return bool(w["claimed_by"]) and (w["claimed_by"] == "me" or (bool(me) and w["claimed_by"] == me))


open_items = [w for w in items if w["status"] == "open"]
ui.kpis([
    ("Open studies", len(open_items), "not yet completed"),
    ("Unclaimed", sum(not w["claimed_by"] for w in open_items), "waiting for a radiologist", "#9A3412"),
    ("Claimed by me", sum(mine(w) for w in open_items), "in my queue", ui.BLUE),
    ("AI flagged, still open", sum(w["ai_kind"] == "abnormal" for w in open_items), "abnormal model result", "#C2410C"),
])

tabs = {
    "Open": lambda w: w["status"] == "open",
    "Unclaimed": lambda w: w["status"] == "open" and not w["claimed_by"],
    "Claimed by me": lambda w: w["status"] == "open" and mine(w),
    "AI flagged": lambda w: w["status"] == "open" and w["ai_kind"] == "abnormal",
    "Completed": lambda w: w["status"] == "completed",
}
tab = st.segmented_control("View", list(tabs), default="Open", label_visibility="collapsed", key="wl_tab",
                           format_func=lambda t: f"{t} · {sum(tabs[t](w) for w in items)}") or "Open"
shown = [w for w in items if tabs[tab](w)]


def act(w, action):
    if action == "claim" and not me:
        st.toast("Enter your name in 'Signed in as' first.")
        return
    try:
        data.worklist_action(w["item_id"], action, me)
        st.toast(f"{ {'claim': 'Claimed', 'release': 'Released', 'complete': 'Completed'}[action]} {w['study_id']}")
    except Exception as e:  # noqa: BLE001
        st.toast(f"{action.capitalize()} failed: {e}")


READS = {"glioma": "Glioma", "meningioma": "Meningioma", "pituitary": "Pituitary tumor", "notumor": "No tumor"}
completing = next((w for w in items if w["item_id"] == st.session_state.get("completing")), None)
if completing:
    with st.container(border=True, key="card_worklist_signoff"):
        st.markdown(f"<div class='t' style='font-size:16px'>Sign off {ui.esc(completing['study_id'])} · "
                    f"{ui.esc(completing['patient'])}</div><div class='d' style='margin-bottom:8px'>AI result: "
                    f"{ui.esc(completing['ai'])}. Record your read; it's compared with the model on the "
                    f"Model decisions page.</div>", unsafe_allow_html=True)
        r1, r2 = st.columns([1, 2])
        options = list(READS)
        default = options.index(completing["predicted_class"]) if completing.get("predicted_class") in options else 0
        read = r1.selectbox("Your read", options, index=default, format_func=READS.get)
        notes = r2.text_input("Notes (optional)")
        b1, b2, _ = st.columns([1, 1, 3])
        if b1.button("Confirm sign-off", key="complete_confirm", width="stretch"):
            try:
                data.worklist_action(completing["item_id"], "complete", me, label=read, notes=notes)
                agree = "agrees with" if read == completing.get("predicted_class") else "disagrees with"
                st.toast(f"Completed {completing['study_id']} · your read {agree} the AI")
                st.session_state.completing = None
                st.rerun()
            except Exception as e:  # noqa: BLE001
                st.error(f"Sign-off failed: {e}")
        if b2.button("Cancel", key="signoff_cancel", width="stretch"):
            st.session_state.completing = None
            st.rerun()


W = [0.8, 1.3, 1.1, 2.4, 0.7, 1.1, 2.4]
with st.container(border=True, key="card_worklist_1"):
    head = st.columns(W, vertical_alignment="center")
    for c, h in zip(head, ["Priority", "Patient", "Sequence", "AI result", "Waiting", "Claimed by", "Actions"]):
        c.markdown(f"<div style='font-size:12px;font-weight:600;color:#475569;text-transform:uppercase;letter-spacing:.04em'>{h}</div>",
                   unsafe_allow_html=True)
    if not shown:
        st.markdown(ui.empty("Nothing here right now."), unsafe_allow_html=True)
    for w in shown:
        st.markdown("<div style='border-top:1px solid #F1F5F9'></div>", unsafe_allow_html=True)
        c = st.columns(W, vertical_alignment="center")
        c[0].markdown(ui.badge(w["priority"], ui.PRIORITY_TONE.get(w["priority"], "gray")), unsafe_allow_html=True)
        c[1].markdown(f"<div class='t'>{ui.esc(w['patient'])}</div><div class='muted'>{ui.esc(w['study_id'])}</div>", unsafe_allow_html=True)
        c[2].markdown(ui.esc(w["sequence"]))
        c[3].markdown(f"<span style='display:inline-block;width:10px;height:10px;border-radius:50%;background:{ui.DOT.get(w['ai_kind'], '#94A3B8')};"
                      f"margin-right:8px'></span>{ui.esc(w['ai'])}", unsafe_allow_html=True)
        c[4].markdown(f"<span style='color:#475569'>{ui.esc(w['waiting'])}</span>", unsafe_allow_html=True)
        if w["status"] == "completed":
            who = "<span style='color:#166534;font-weight:600'>Completed</span>"
        elif not w["claimed_by"]:
            who = "<span style='color:#9A3412;font-weight:600'>Unclaimed</span>"
        elif mine(w):
            who = "<b>You</b>"
        else:
            who = f"<span style='color:#334155'>{ui.esc(w['claimed_by'])}</span>"
        c[5].markdown(who, unsafe_allow_html=True)
        a = c[6].columns(3)
        if a[0].button("Open", key=f"open_{w['item_id']}", width="stretch"):
            st.session_state.selected_study = w["study_id"]
            st.switch_page("views/task_detail.py", query_params={"study": w["study_id"]})
        if w["status"] == "open" and not w["claimed_by"]:
            if a[1].button("Claim", key=f"claim_{w['item_id']}", type="primary", width="stretch"):
                act(w, "claim"); st.rerun()  # noqa: E702
        elif w["status"] == "open" and mine(w):
            if a[1].button("Release", key=f"release_{w['item_id']}", width="stretch"):
                act(w, "release"); st.rerun()  # noqa: E702
            if a[2].button("Complete", key=f"complete_{w['item_id']}", width="stretch"):
                st.session_state.completing = w["item_id"]; st.rerun()  # noqa: E702

st.markdown("<div class='muted' style='margin-top:12px'>Claim → POST /worklist/{item_id}/claim · Release → /release · "
            "Complete → /complete</div>", unsafe_allow_html=True)
