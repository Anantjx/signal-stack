"""Register a company and launch public-site research."""

import streamlit as st

from ui.api_client import api

st.title("Company Setup")
st.write("Add a company to research its public website and start a ten-question interview.")

with st.form("company_setup", clear_on_submit=True):
    name = st.text_input("Company name", max_chars=250)
    website = st.text_input("Company website", placeholder="https://example.org", max_chars=2048,
                            help="Enter the organization's public website URL.")
    submitted = st.form_submit_button("Create company and research", type="primary")
if submitted:
    url = website.strip()
    if url and "://" not in url:
        url = f"https://{url}"
    company = api("POST", "/companies", {"name": name, "website": url})
    st.session_state["new_company_id"] = company["id"]
    api("POST", f"/companies/{company['id']}/research-runs")
    st.switch_page("views/profile.py")

active = st.session_state.get("active_company")
if active:
    st.subheader("Selected company")
    st.text(active["name"])
    st.link_button("Company website", active["website"])
    st.page_link("views/profile.py", label="Open company profile")
    st.page_link("views/interview.py", label="Open interview")
