"""Streamlit navigation and shared company selection."""

import streamlit as st

from ui.api_client import api

st.set_page_config(page_title="Signal Stack", page_icon="📡", layout="wide")
page = st.navigation({
    "Workspace": [
        st.Page("views/setup.py", title="Setup", icon=":material/home:", default=True),
        st.Page("views/profile.py", title="Profile", icon=":material/badge:"),
        st.Page("views/interview.py", title="Interview", icon=":material/chat:"),
    ],
    "Monitor": [
        st.Page("views/signal_stack.py", title="Signal Stack", icon=":material/search:"),
        st.Page("views/source_manager.py", title="Source Manager", icon=":material/folder_open:"),
        st.Page("views/feed.py", title="Intelligence Feed", icon=":material/monitoring:"),
    ],
    "Reports": [
        st.Page("views/briefs.py", title="Monday Brief", icon=":material/summarize:"),
        st.Page("views/settings.py", title="Settings", icon=":material/settings:"),
    ],
})

companies = {company["id"]: company for company in api("GET", "/companies")}
new_company_id = st.session_state.pop("new_company_id", None)
st.session_state["active_company"] = None
if companies:
    if new_company_id in companies:
        st.session_state["company_selector"] = new_company_id
    elif st.session_state.get("company_selector") not in companies:
        saved_id = st.query_params.get("company")
        st.session_state["company_selector"] = next((key for key in companies if str(key) == saved_id), next(iter(companies)))
    company_id = st.sidebar.selectbox("Company", list(companies), key="company_selector",
                                      format_func=lambda key: companies[key]["name"])
    if st.query_params.get("company") != str(company_id):
        st.query_params["company"] = str(company_id)
    st.session_state["active_company"] = companies[company_id]
    view = (company_id, page.url_path)
    previous_view = st.session_state.get("workspace_view")
    if previous_view is not None and previous_view != view:
        st.session_state.pop(f"profile_snapshot_{previous_view[0]}", None)
    st.session_state["workspace_view"] = view
st.sidebar.caption("Signal Stack · Company intelligence")
page.run()
