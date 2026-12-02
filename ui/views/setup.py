"""Register a company and launch public-site research."""

import streamlit as st

from ui.api_client import api

st.caption("SIGNAL STACK  /  WORKSPACE")
st.title("Company Setup")
st.write("Start with a public website. Review the evidence, approve sources, and turn the updates into a weekly brief.")

columns = st.columns([3, 2])
with columns[0]:
    with st.form("company_setup"):
        st.subheader("Open a workspace")
        name = st.text_input("Company name", placeholder="e.g. InAmigos Foundation", max_chars=250)
        website = st.text_input("Company website", placeholder="https://example.org", max_chars=2048)
        st.caption("Use the same website to reopen a saved workspace.")
        if st.form_submit_button("Open workspace", type="primary"):
            url = website.strip()
            if not url or not name.strip():
                st.warning("Enter the organization name and its public website.")
            else:
                if "://" not in url:
                    url = f"https://{url}"
                company = api("POST", "/companies?reuse_existing=true", {"name": name, "website": url})
                st.session_state["new_company_id"] = company["id"]
                api("POST", f"/companies/{company['id']}/research-runs?initial_only=true")
                st.switch_page("views/profile.py")

active = st.session_state.get("active_company")
with columns[1].container(border=True):
    if active:
        st.caption("CURRENT WORKSPACE")
        st.subheader(active["name"])
        path = f"/companies/{active['id']}"
        interview = api("GET", f"{path}/interview")
        sources = api("GET", f"{path}/sources")
        approved = sum(row["status"] == "approved" for row in sources)
        pending = sum(row["status"] == "discovered" for row in sources)
        interview_col, source_col = st.columns(2)
        interview_col.metric("Interview progress", f"{interview['answered_or_skipped']}/{interview['total']}")
        source_col.metric("Approved sources", approved)
        if approved:
            st.page_link("views/briefs.py", label="Open Monday Brief", icon=":material/arrow_forward:")
        elif pending:
            st.page_link("views/source_manager.py", label=f"Review {pending} suggested sources",
                         icon=":material/arrow_forward:")
        else:
            st.page_link("views/signal_stack.py", label="Find sources", icon=":material/arrow_forward:")
        st.page_link("views/profile.py", label="View company profile", icon=":material/badge:")
        st.page_link("views/interview.py", label="Open interview", icon=":material/chat:")
    else:
        st.subheader("What happens next?")
        st.markdown("1. Review the company profile\n2. Find and approve useful sources\n3. Read the weekly brief")
