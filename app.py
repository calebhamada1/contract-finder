"""Contract Finder website. Run with:  python -m streamlit run app.py --server.port 8765"""

import streamlit as st

from company import load_profile
from ui import apply_style

st.set_page_config(page_title="Contract Finder", page_icon="assets/icon.svg", layout="wide")
st.logo("assets/logo.svg", icon_image="assets/icon.svg", size="large")
apply_style()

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
    ],
    "Settings": [
        st.Page("views/profile.py", title="Company Profile", icon=":material/apartment:",
                default=not has_profile),
        st.Page("views/detail.py", title="Posting", icon=":material/description:", visibility="hidden"),
    ],
}

st.navigation(pages).run()
