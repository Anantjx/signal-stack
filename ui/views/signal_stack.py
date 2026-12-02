"""Discover and review company-specific source suggestions."""

import streamlit as st

from ui.api_client import api, current_company
from ui.run_status import watch_runs

st.title("Signal Stack")
company = current_company()
path = f"/companies/{company['id']}"
runs_path = f"{path}/discovery-runs"
runs = api("GET", runs_path)
st.text(company["name"])
st.caption("Find public evidence about customers, competitors and the market. You choose which sources to monitor.")
sources = api("GET", f"{path}/sources")
discovered = [source for source in sources if source["status"] == "discovered"]
approved = [source for source in sources if source["status"] == "approved"]
left, right = st.columns(2)
left.metric("Ready to review", len(discovered))
right.metric("Approved for monitoring", len(approved))
st.page_link("views/source_manager.py", label="Review and approve sources", icon=":material/arrow_forward:")

if not watch_runs(runs_path, runs, "Searching for sources. Results will appear here when the search finishes."):
    profile = api("GET", f"{path}/profile")
    interview = api("GET", f"{path}/interview")
    sharing = any(row["use_for_discovery"] for row in profile["facts"] + interview["turns"])
    if sharing:
        if st.button("Run source discovery", type="primary"):
            api("POST", runs_path)
            st.rerun()
        st.caption('Change what to follow by editing the opted-in "Monitoring focus" in Profile.')
    else:
        verified = {row["id"] for row in profile["facts"]
                    if row["status"] == "VERIFIED" and not row["manually_edited"]}
        with st.container(border=True):
            st.subheader("Choose what discovery can use")
            if verified:
                st.write("You can use the verified website facts below in public searches. This saves your choice for future searches.")
                st.dataframe([{"Fact": row["fact"], "Value": row["value"], "Source": row["source_url"]}
                              for row in profile["facts"] if row["id"] in verified], hide_index=True,
                             column_config={"Source": st.column_config.LinkColumn()})
                if st.button("Use these public facts and find sources", type="primary"):
                    facts = [{key: value for key, value in row.items() if key != "manually_edited"}
                             for row in profile["facts"]]
                    for row in facts:
                        row["use_for_discovery"] = row["id"] in verified
                    api("PUT", f"{path}/profile", {"version": profile["version"], "facts": facts})
                    st.session_state.pop(f"profile_snapshot_{company['id']}", None)
                    api("POST", runs_path)
                    st.rerun()
            else:
                st.info("Choose a public profile fact or interview answer to start discovery.")
            st.page_link("views/profile.py", label="Choose individual facts in Profile")
            st.page_link("views/interview.py", label="Open interview")

for run in runs:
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
        rows = [{"Title": row["title"], "Reason": row["reason"], "Specific": row["specific_score"],
                 "Recent": row["recent_score"], "Credible": row["credible_score"], "Health": row["health"],
                 "URL": row["url"] if category != "Internal" else None} for row in approved if row["category"] == category]
        if rows:
            st.dataframe(rows, hide_index=True, column_config={"URL": st.column_config.LinkColumn()})
        else:
            st.caption(f"No approved {category.lower()} sources yet.")

st.subheader("Suggested sources")
suggestions = [{"Title": row["title"], "Category": row["category"], "Specific": row["specific_score"],
                "Recent": row["recent_score"], "Credible": row["credible_score"], "Reason": row["reason"],
                "Evidence": row["evidence_snippet"], "URL": row["url"]} for row in discovered
               if row["category"] != "Internal"]
if suggestions:
    st.dataframe(suggestions, hide_index=True, column_config={"URL": st.column_config.LinkColumn()})
else:
    st.info("No unreviewed public source suggestions.")
