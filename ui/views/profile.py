"""Review page access results and edit the evidence-labeled profile."""

import pandas as pd
import streamlit as st

from ui.api_client import api, current_company
from ui.run_status import watch_runs

st.title("Company Profile")
company = current_company()
st.text(company["name"])
path = f"/companies/{company['id']}"
runs_path = f"{path}/research-runs"
runs = api("GET", runs_path)
latest = runs[0] if runs else None
running = latest is not None and latest["status"] == "running"
key = f"profile_snapshot_{company['id']}"

research, refresh = st.columns(2)
if research.button("Research public website", disabled=running):
    api("POST", runs_path)
    st.session_state.pop(key, None)
    st.rerun()
if refresh.button("Refresh results"):
    st.session_state.pop(key, None)
    st.rerun()

if watch_runs(runs_path, runs, "Research is running. Profile facts will appear here when it's done.", reset_key=key):
    st.page_link("views/interview.py", label="Continue to interview")
    st.stop()

if latest:
    summary = f"Latest research: {latest['status']} · {latest['fact_count']} facts saved"
    (st.success if latest["status"] == "completed" else st.info)(summary)
    if latest["error"]:
        st.warning(latest["error"])

if runs:
    with st.expander("Research history and page access"):
        for run in runs:
            st.text(f"{run['started']} · {run['status']} · {run['fact_count']} facts saved")
            if run["error"]:
                st.text(run["error"])
            if run["pages"]:
                st.dataframe(pd.DataFrame(run["pages"]), hide_index=True,
                             column_config={"url": st.column_config.LinkColumn("Page URL")})

if key not in st.session_state:
    st.session_state[key] = api("GET", f"{path}/profile")
profile = st.session_state[key]
columns = ["id", "fact", "value", "status", "source_url", "evidence_snippet", "use_for_discovery"]
frame = pd.DataFrame(profile["facts"], columns=columns).astype({"id": "Int64"})
for column in ("fact", "value", "status", "source_url", "evidence_snippet"):
    frame[column] = frame[column].astype("string")
frame["use_for_discovery"] = frame["use_for_discovery"].astype("boolean")

st.subheader("Profile facts")
st.caption("Verified rows cite a URL. Enable Public discovery only for facts safe to use in public searches.")
if not profile["facts"]:
    st.info("Add what you know below, or continue to the interview while you gather more information.")
with st.form(f"profile_{company['id']}_{profile['version']}"):
    frame = st.data_editor(
        frame, num_rows="dynamic", hide_index=True, disabled=["id"],
        column_config={
            "id": None,
            "use_for_discovery": st.column_config.CheckboxColumn("Public discovery", default=False),
            "fact": st.column_config.TextColumn("Fact", max_chars=250),
            "value": st.column_config.TextColumn("Value", max_chars=600),
            "status": st.column_config.SelectboxColumn(
                "Status", options=["VERIFIED", "ASSUMPTION", "USER_PROVIDED"], default="USER_PROVIDED",
            ),
            "source_url": st.column_config.TextColumn("Source URL"),
            "evidence_snippet": st.column_config.TextColumn("Evidence snippet", max_chars=600),
        },
    )
    if st.form_submit_button("Save profile", type="primary"):
        facts = frame.astype(object).where(frame.notna(), None).to_dict("records")
        for fact in facts:
            fact["id"] = int(fact["id"]) if fact["id"] is not None else None
            fact["status"] = fact["status"] or "USER_PROVIDED"
            fact["use_for_discovery"] = bool(fact["use_for_discovery"])
            fact["evidence_snippet"] = fact["evidence_snippet"] or None
        st.session_state[key] = api("PUT", f"{path}/profile", {"version": profile["version"], "facts": facts})
        st.session_state["profile_saved"] = True
        st.rerun()
if st.session_state.pop("profile_saved", False):
    st.success("Profile saved.")
interview, discovery = st.columns(2)
interview.page_link("views/interview.py", label="Continue to interview", icon=":material/chat:")
discovery.page_link("views/signal_stack.py", label="Find sources", icon=":material/arrow_forward:")
