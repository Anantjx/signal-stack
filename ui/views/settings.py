"""Save scheduling preferences and inspect manual and scheduled work."""

from datetime import time

import streamlit as st

from ui.api_client import api, current_company

st.title("Settings")
company = current_company()
path = f"/companies/{company['id']}"
settings = api("GET", f"{path}/settings")
st.subheader("Automatic schedule")
st.caption("Save to activate Monday briefs and the source audit for this company. Use 0 for optional frequencies to turn them off.")
with st.form(f"settings_{company['id']}"):
    timezone = st.text_input("IANA timezone", settings["timezone"], max_chars=80)
    briefing_time = st.time_input("Monday briefing time", value=time.fromisoformat(settings["briefing_time"]), step=60)
    monitor = st.number_input("Monitoring interval in hours", 0, 168, settings["monitoring_hours"])
    refresh = st.number_input("Source discovery refresh in days", 0, 90, settings["source_refresh_days"])
    audit_day = st.number_input("Audit day of month", 1, 28, settings["audit_day"])
    months = st.number_input("Audit interval in months", 1, 12, settings["audit_every_months"])
    if st.form_submit_button("Save schedule", type="primary"):
        api("PUT", f"{path}/settings", {"timezone": timezone, "briefing_time": briefing_time.strftime("%H:%M"),
                                       "monitoring_hours": monitor, "source_refresh_days": refresh,
                                       "audit_day": audit_day, "audit_every_months": months})
        st.success("Schedule saved.")

st.subheader("Operations dashboard")
st.button("Refresh run history")
jobs = api("GET", f"{path}/job-runs")
active = any(run["status"] == "running" for run in jobs)
commands = {"monitor": "Run monitoring", "crawl": "Crawl only", "analysis": "Analyze only", "brief": "Run brief",
            "audit": "Run source audit", "source-refresh": "Refresh source suggestions"}
for column, (job, label) in zip(st.columns(3) + st.columns(3), commands.items()):
    if column.button(label, disabled=active):
        api("POST", f"{path}/job-runs/{job}")
        st.rerun()
if not jobs:
    st.caption("No operations have run for this company yet.")
for run in jobs:
    with st.expander(f"{run['job']} · {run['status']} · {run['trigger']} · {run['started']}"):
        if run["error"]:
            st.warning(run["error"])
        details = run["details"]
        if details.get("report"):
            report = details["report"]
            st.write("Source health", report["health_counts"])
            for key, heading in {"dead": "Dead URLs", "duplicate_groups": "Duplicate groups", "inactive": "Inactive sources",
             "declining": "Declining availability", "declining_relevance": "Declining strategic relevance",
             "scope_review": "Sources to reassess after a focus change",
             "removal_recommendations": "Removal recommendations", "recommendations": "Unapproved recommendations"}.items():
                st.write(heading, report.get(key) or "None found")
        metrics = {key: value for key, value in details.items() if key != "report"}
        if metrics:
            st.json(metrics)

st.subheader("Crawl runs and source failures")
runs = {run["id"]: run for run in api("GET", f"{path}/crawl-runs")}
if not runs:
    st.caption("No crawls have run for this company yet.")
else:
    run_id = st.selectbox("Crawl run", list(runs), key=f"crawl_{company['id']}",
                         format_func=lambda key: f"{key} · {runs[key]['status']} · {runs[key]['started']}")
    if runs[run_id]["error"]:
        st.warning(runs[run_id]["error"])
    st.json(runs[run_id]["counts"])
    for result in api("GET", f"{path}/crawl-runs/{run_id}/sources"):
        st.text(f"{result['title']} · {result['health']} · {result['checked_at']}")
        if result["failures"]:
            st.json(result["failures"])
