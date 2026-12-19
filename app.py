"""Contract Finder website. Run with:  python -m streamlit run app.py --server.port 8765"""

import logging

import streamlit as st

import state
from company import load_profile
from logs_setup import setup_logging
from ui import apply_style, footer

st.set_page_config(page_title="Contract Finder", page_icon="assets/icon.svg", layout="wide")
st.logo("assets/logo.svg", icon_image="assets/icon.svg", size="large")
apply_style()
setup_logging()

# Once per browser session: remember when you were last here, for the New / Updated badges.
if "prev_visit" not in st.session_state:
    st.session_state.prev_visit = state.start_visit()

has_profile = load_profile() is not None

pages = {
    "Explore": [
        st.Page("views/matches.py", title="Today's Matches", icon=":material/target:", default=has_profile),
        st.Page("views/market.py", title="Market Map", icon=":material/map:"),
        st.Page("views/postings.py", title="All Postings", icon=":material/table_rows:"),
        st.Page("views/search.py", title="Search", icon=":material/search:"),
    ],
    "Business development": [
        st.Page("views/pipeline_board.py", title="Pipeline", icon=":material/view_kanban:"),
        st.Page("views/recompetes.py", title="Contracts Ending Soon", icon=":material/event_repeat:",
                url_path="ending_soon"),
        st.Page("views/competitors.py", title="Competitors", icon=":material/groups:", url_path="competitors"),
        st.Page("views/forecasts.py", title="Agency Forecasts", icon=":material/calendar_month:",
                url_path="forecasts"),
        st.Page("views/digest.py", title="Email Digest", icon=":material/mail:", url_path="digest"),
    ],
    "Settings": [
        st.Page("views/profile.py", title="Company Profile", icon=":material/apartment:",
                default=not has_profile),
        st.Page("views/how_scoring.py", title="How the score works", icon=":material/calculate:",
                url_path="how_scoring_works"),
        st.Page("views/about.py", title="About", icon=":material/info:", url_path="about"),
        st.Page("views/detail.py", title="Posting", icon=":material/description:", visibility="hidden"),
    ],
}

page = st.navigation(pages)

# Local usage counter: one page view each time you open a page (not on every click).
if st.session_state.get("last_page") != page.title:
    st.session_state.last_page = page.title
    state.count(f"view: {page.title}")

try:
    page.run()
except Exception as e:  # noqa: BLE001  (last safety net: never show a stack trace)
    # st.stop(), st.rerun() and st.switch_page() work by raising; let those through.
    if type(e).__name__ in {"StopException", "RerunException"}:
        raise
    logging.getLogger("contract_finder").exception("Page %s failed", page.title)
    st.error("Something went wrong on this page. The details were saved to logs/app.log. "
             "Try reloading, or go back to Today's Matches.", icon=":material/error:")
finally:
    footer()
