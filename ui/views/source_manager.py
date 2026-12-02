"""Approve, remove and upload sources; review source-specific history."""

from urllib.parse import urlencode

import streamlit as st

from ui.api_client import api, current_company

st.title("Source Manager")
company = current_company()
path = f"/companies/{company['id']}"
st.caption("Only approved sources are monitored. Approving an RSS feed also permits its same-site article links.")
with st.expander("Add a public web page or RSS feed"):
    with st.form("public_source"):
        title = st.text_input("Title", max_chars=250)
        url = st.text_input("Public URL", max_chars=2048)
        category = st.selectbox("Category", ["Customers", "Competitors", "Market"])
        reason = st.text_area("Reason to monitor", max_chars=600)
        if st.form_submit_button("Add source"):
            row = api("POST", f"{path}/sources", {"title": title, "url": url, "category": category, "reason": reason})
            st.session_state[f"source_{company['id']}"] = row["id"]
            st.rerun()
with st.expander("Upload an internal document"):
    with st.form("internal_source", clear_on_submit=True):
        file = st.file_uploader("CSV, Excel, PDF or plain text (up to 5 MB)", type=["csv", "xlsx", "xls", "pdf", "txt"])
        reason = st.text_input("Reason to monitor", max_chars=600, key="upload_purpose")
        if st.form_submit_button("Upload"):
            if file is None:
                st.warning("Select a file first.")
            else:
                row = api("POST", f"{path}/uploads", files={"file": (file.name, file.getvalue())}, form={"reason": reason})
                st.session_state[f"source_{company['id']}"] = row["id"]
                st.rerun()

sources = api("GET", f"{path}/sources")
if not sources:
    st.info("Add, upload or discover a source to review.")
    st.page_link("views/signal_stack.py", label="Find sources", icon=":material/search:")
    st.stop()

pending = [row["id"] for row in sources if row["status"] == "discovered"]
approved = sum(row["status"] == "approved" for row in sources)
left, right = st.columns(2)
left.metric("Awaiting review", len(pending))
right.metric("Approved sources", approved)
if approved:
    st.page_link("views/briefs.py", label="Open Monday Brief", icon=":material/arrow_forward:")

by_id = {row["id"]: row for row in sources}
options = pending + [row["id"] for row in sources if row["status"] != "discovered"]
source_key = f"source_{company['id']}"
next_id = st.session_state.pop(f"next_{source_key}", None)
if next_id in by_id:
    st.session_state[source_key] = next_id
source_id = st.selectbox("Review source", options, key=source_key,
                          format_func=lambda key: f"{by_id[key]['title']} · {by_id[key]['category']}")
source = by_id[source_id]
with st.container(border=True):
    st.text(source["title"])
    st.caption(f"{source['status'].title()} · Specific {source['specific_score']}/5 · "
               f"Recent {source['recent_score']}/5 · Credible {source['credible_score']}/5")
    st.text(source["reason"])
    if source["evidence_snippet"]:
        st.text(source["evidence_snippet"])
    if source["url"].startswith(("http://", "https://")):
        st.link_button("Open source", source["url"])
    approve, remove = st.columns(2)
    decision = None
    if approve.button("Approve source", type="primary", disabled=source["status"] == "approved"):
        decision = "approved"
    if remove.button("Remove source", disabled=source["status"] == "removed"):
        decision = "removed"
    if decision:
        api("PATCH", f"{path}/sources/{source_id}", {"status": decision})
        remaining = next((key for key in pending if key != source_id), None)
        if source_id in pending and remaining is not None:
            st.session_state[f"next_{source_key}"] = remaining
        st.toast(f"Source {decision}.")
        st.rerun()
with st.expander("All sources and health"):
    st.dataframe([{"Title": row["title"], "Category": row["category"], "Decision": row["status"],
                   "Health": row["health"], "Specific": row["specific_score"], "Recent": row["recent_score"],
                   "Credible": row["credible_score"], "Last checked": row["last_checked"]} for row in sources],
                 hide_index=True)
with st.expander("Review history and document versions"):
    events = api("GET", f"{path}/sources/{source_id}/history")
    if events:
        st.dataframe(events, hide_index=True)
    page = api("GET", f"{path}/document-history?{urlencode({'source_id': source_id})}")
    if page["items"]:
        st.dataframe(page["items"], hide_index=True, column_config={"url": st.column_config.LinkColumn()})
    else:
        st.caption("No recorded observations for this source yet.")
