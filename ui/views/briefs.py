"""Preview and export weekly briefs, and track their recommended actions."""

import streamlit as st

from ui.api_client import api, current_company
from ui.run_status import watch_runs

st.title("Monday Morning Brief")
company = current_company()
path = f"/companies/{company['id']}"
jobs_path = f"{path}/job-runs"
jobs = api("GET", jobs_path)
st.text(company["name"])
sources = api("GET", f"{path}/sources")
has_approved = any(source["status"] == "approved" for source in sources)
busy = watch_runs(jobs_path, jobs, "Work is in progress. This page will update when the run finishes.")
if not has_approved:
    st.info("Approve a source first so the next brief has evidence to work with.")
    st.page_link("views/source_manager.py", label="Review sources", icon=":material/arrow_forward:")
if st.button("Run Monday brief", type="primary", disabled=busy or not has_approved):
    api("POST", f"{path}/job-runs/brief")
    st.rerun()
latest = next((job for job in jobs if job["job"] == "brief"), None)
if latest is None and jobs:
    latest = next(iter(api("GET", f"{jobs_path}?job=brief")), None)
if latest:
    st.caption(f"Latest brief job: {latest['status']} · {latest['started']}")
    if latest["error"]:
        st.warning(latest["error"])

briefs = {brief["id"]: brief for brief in api("GET", f"{path}/briefs")}
if not briefs:
    if has_approved and not busy:
        st.info("Run your first brief now, or set up automatic Monday briefs in Settings.")
    st.stop()
brief_id = st.selectbox("Week of", list(briefs), format_func=lambda key: briefs[key]["week"], key=f"brief_{company['id']}")
endpoint = f"{path}/briefs/{brief_id}"
brief = api("GET", endpoint)
name = f"monday-brief-{brief['week']}"
md, pdf = st.columns(2)
md.download_button("Download Markdown", brief["markdown"], f"{name}.md", "text/markdown", on_click="ignore")
pdf.download_button("Download PDF", api("GET", f"{endpoint}/export/pdf", binary=True),
                    f"{name}.pdf", "application/pdf", on_click="ignore")
st.markdown(brief["markdown"])

st.subheader("Action tracking")
if not brief["actions"]:
    st.caption("No actions were supported by this brief's evidence.")
statuses = ["open", "in_progress", "done", "dismissed"]
for action in brief["actions"]:
    with st.expander(f"{action['status'].replace('_', ' ').title()} · {action['action']}"):
        st.text(f"{action['priority']} priority · {action['reason']}")
        with st.form(f"track_{action['id']}"):
            owner = st.text_input("Owner", action["owner"], max_chars=160)
            status = st.selectbox("Status", statuses, index=statuses.index(action["status"]))
            if st.form_submit_button("Save action", disabled=busy):
                api("PATCH", f"{endpoint}/actions/{action['id']}", {"owner": owner, "status": status})
                st.rerun()
