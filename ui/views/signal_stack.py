"""Discover and review company-specific source suggestions."""

import streamlit as st

from ui.api_client import api, current_company

st.title("Signal Stack")
company = current_company()
path = f"/companies/{company['id']}"
st.caption("Discovery uses the profile facts and interview answers you marked for public discovery. Results require approval.")
st.caption('For a scope change, edit an opted-in profile fact named "Monitoring focus", then run discovery again.')
st.page_link("views/source_manager.py", label="Review, approve or upload sources")
if st.button("Run source discovery", type="primary"):
    api("POST", f"{path}/discovery-runs")
    st.rerun()
st.button("Refresh discovery results")

for run in api("GET", f"{path}/discovery-runs"):
    with st.expander(f"Run {run['id']} · {run['status']} · {run['started']}"):
        st.write(f"{run['source_count']} source candidates · {run['competitor_count']} competitor or substitute candidates")
        for category in ("Customers", "Competitors", "Market", "Internal"):
            if terms := run["plan"].get(category):
                st.text(f"{category}: {', '.join(terms)}")
        scope = run["plan"].get("scope_review", {})
        if "previous_focus" in scope:
            st.subheader("Monitoring focus changed")
            st.text(f"Previous: {scope['previous_focus']}\nCurrent: {scope['focus']}")
            for key, title in (("review", "Approved sources to review"), ("suggestions", "Suggestions for the new focus")):
                st.write(title)
                if scope[key]:
                    st.dataframe(scope[key], hide_index=True, column_config={"url": st.column_config.LinkColumn()})
                else:
                    st.caption("No matches in this run.")
        for failure in run["failures"]:
            st.warning(f"{failure['provider']}: {failure['message']}")

st.subheader("Competitors and substitutes")
candidates = api("GET", f"{path}/competitors")
if not candidates:
    st.info("No evidence-supported candidates to display yet.")
for candidate in candidates:
    with st.expander(f"{candidate['name']} · {candidate['type']}"):
        st.text(candidate["reason"])
        if candidate["published_at"]:
            st.caption(f"Published: {candidate['published_at']}")
        st.text(candidate["evidence_snippet"])
        st.link_button("Open candidate evidence", candidate["url"])

sources = api("GET", f"{path}/sources")
st.subheader("Approved monitoring sources")
categories = ("Customers", "Competitors", "Market", "Internal")
for category, tab in zip(categories, st.tabs(categories)):
    with tab:
        approved = [{"Title": row["title"], "Reason": row["reason"], "Specific": row["specific_score"],
                     "Recent": row["recent_score"], "Credible": row["credible_score"], "Health": row["health"],
                     "URL": row["url"] if category != "Internal" else None} for row in sources
                    if row["status"] == "approved" and row["category"] == category]
        if approved:
            st.dataframe(approved, hide_index=True, column_config={"URL": st.column_config.LinkColumn()})
        else:
            st.caption(f"No approved {category.lower()} sources yet.")

st.subheader("Suggested sources")
suggestions = [{"Title": row["title"], "Category": row["category"], "Specific": row["specific_score"],
                "Recent": row["recent_score"], "Credible": row["credible_score"], "Reason": row["reason"],
                "Evidence": row["evidence_snippet"], "URL": row["url"]} for row in sources
               if row["status"] == "discovered" and row["category"] != "Internal"]
if suggestions:
    st.dataframe(suggestions, hide_index=True, column_config={"URL": st.column_config.LinkColumn()})
else:
    st.info("No unreviewed public source suggestions.")
