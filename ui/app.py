"""Streamlit navigation and shared company selection."""

import streamlit as st

from ui.api_client import api

st.set_page_config(page_title="Signal Stack", page_icon="📡", layout="wide")
page = st.navigation([
    st.Page("views/setup.py", title="Setup", default=True),
    st.Page("views/profile.py", title="Profile"),
    st.Page("views/interview.py", title="Interview"),
    st.Page("views/signal_stack.py", title="Signal Stack"),
    st.Page("views/source_manager.py", title="Source Manager"),
    st.Page("views/feed.py", title="Intelligence Feed"),
    st.Page("views/briefs.py", title="Monday Brief"),
    st.Page("views/settings.py", title="Settings"),
])

companies = {company["id"]: company for company in api("GET", "/companies")}
new_company_id = st.session_state.pop("new_company_id", None)
if new_company_id is not None:
    st.session_state["company_selector"] = new_company_id
st.session_state["active_company"] = None
if companies:
    company_id = st.sidebar.selectbox("Company", list(companies), key="company_selector",
                                     format_func=lambda key: companies[key]["name"])
    st.session_state["active_company"] = companies[company_id]
st.sidebar.caption("Signal Stack · Company intelligence")
page.run()
