"""All Postings: every posting, filtered from the left rail. "?view=matches" opens it on your matches."""

import streamlit as st

from company import load_profile
from list_ui import active_chips, results, sidebar_filters
from ui import page_header

P = "ap_"  # key prefix for this page's filters
profile = load_profile()

# Coming from "See all matches" on the dashboard: start on the matches view.
if st.query_params.get("view") == "matches" and not st.session_state.get(P + "from_link"):
    st.session_state[P + "from_link"] = True
    st.session_state[P + "min_score"] = 50
    st.session_state[P + "ineligible"] = False

page_header("All Postings", "Every posting pulled from SAM.gov. Use the filters on the left; "
            "click a title to open it.", eyebrow="Explore")
if not profile:
    st.caption("Set up your company profile to see a fit score on every posting.")

f = sidebar_filters(P)
active_chips(P)
results(P, f, "No postings match these filters. Try removing a filter above, or turn on <b>Show closed</b>.")
