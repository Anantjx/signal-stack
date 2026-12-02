"""Filter ranked, source-cited company intelligence."""

from urllib.parse import urlencode

import streamlit as st

from ui.api_client import api, current_company

st.title("Intelligence Feed")
company = current_company()
path = f"/companies/{company['id']}"
st.page_link("views/settings.py", label="Run monitoring or inspect recent crawls")
category_col, type_col, status_col = st.columns(3)
category = category_col.selectbox("Category", ["All", "Customers", "Competitors", "Market", "Internal"])
kind = type_col.selectbox("Type", ["All", "opportunity", "threat", "neutral"])
verification = status_col.selectbox("Verification", ["All", "Verified", "Not verified"])
left, right = st.columns(2)
search = left.text_input("Search title, evidence or interpretation", max_chars=100)
competitor = right.text_input("Competitor name (exact)", max_chars=120)
since = left.date_input("Observed from (UTC)", value=None)
until = right.date_input("Observed through (UTC)", value=None)
min_rank = left.slider("Minimum rank", 0, 100, 0)
sort = right.selectbox("Order", ["rank", "newest"])
min_relevance = left.slider("Minimum relevance", 0, 100, 0)
min_impact = right.slider("Minimum impact", 0, 100, 0)
if since and until and since > until:
    st.warning("The end date must be on or after the start date.")
    st.stop()
params = {"min_rank": min_rank, "min_relevance": min_relevance, "min_impact": min_impact, "sort": sort, "limit": 20}
for name, value in {"category": category, "type": kind, "q": search.strip(), "competitor": competitor.strip(),
                    "since": since, "until": until}.items():
    if value and value != "All":
        params[name] = value
if verification != "All":
    params["verified"] = verification == "Verified"

query = urlencode(params)
page_key = f"feed_page_{company['id']}"
stored_query, offset = st.session_state.get(page_key, (None, 0))
if stored_query != query:
    offset = 0
page = api("GET", f"{path}/signals?{query}&offset={offset}")
if not page["items"]:
    st.info("No signals match these filters. Approve sources and run monitoring to crawl and analyze them.")
for item in page["items"]:
    with st.expander(f"{item['rank_score']:.1f} · {item['title']}"):
        st.caption(f"{item['category']} · {item['type'].title()} · {item['business_area']} · Urgency {item['urgency']}/100")
        if item["competitor"]:
            st.text(f"Competitor: {item['competitor']}")
        st.text(f"{item['verification_status']}: {item['what_happened']}")
        st.caption(f"Event: {item['event_date'] or 'unknown'} · Published: {item['published_at'] or 'unknown'} "
                   f"· First observed: {item['discovered_at']}")
        st.text(f"INTERPRETATION: {item['why_it_matters']}")
        st.text(f"Suggested action ({item['suggested_owner']}): {item['suggested_action']}")
        st.text(item["rank_explanation"])
        st.caption(f"Source reliability {item['reliability']}/100 · Evidence strength {item['evidence_strength']}/100 "
                   f"· Strategic relevance {item['strategic_relevance']}/100 · Impact {item['impact']}/100")
        if item["source_url"].startswith(("http://", "https://")):
            st.link_button("Open item", item["source_url"])
            if not item["verified"] and item["approved_source_url"] != item["source_url"]:
                st.link_button("Open feed evidence", item["approved_source_url"])
        else:
            st.caption("Source: internal upload")

back, forward = st.columns(2)
if back.button("Previous page", disabled=offset == 0):
    st.session_state[page_key] = (query, max(0, offset - 20))
    st.rerun()
if forward.button("Next page", disabled=not page["has_more"]):
    st.session_state[page_key] = (query, offset + 20)
    st.rerun()
