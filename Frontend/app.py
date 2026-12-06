import streamlit as st
import ui

st.set_page_config(page_title="Brain MRI Triage", layout="wide", initial_sidebar_state="expanded")
ui.setup()

monitoring = st.Page("views/monitoring.py", title="Monitoring", default=True)
tasks = st.Page("views/live_tasks.py", title="Live tasks", url_path="tasks")
stats = st.Page("views/model_stats.py", title="Model decisions & stats", url_path="stats")
worklist = st.Page("views/worklist.py", title="Radiologist worklist", url_path="worklist")
detail = st.Page("views/task_detail.py", title="Task detail", url_path="task")
demo = st.Page("views/demo.py", title="Demo & internals", url_path="demo")

nav = st.navigation([monitoring, tasks, stats, worklist, demo, detail], position="hidden")
st.session_state.setdefault("user", "")

# Sidebar exactly like the design: brand + four items. Task detail counts as "Live tasks".
active_path = "tasks" if nav.url_path == "task" else nav.url_path
with st.sidebar:
    st.markdown("<div class='brand'><div class='n'>Brain MRI Triage</div><div class='v'>v0.1.0</div></div>",
                unsafe_allow_html=True)
    for p in (monitoring, tasks, stats, worklist, demo):
        with st.container(key=f"nav_{'on' if p.url_path == active_path else 'off'}_{p.url_path}"):
            st.page_link(p, label=p.title)

nav.run()
