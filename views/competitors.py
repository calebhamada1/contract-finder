"""Competitors: the companies that win federal contracts in your industry codes, and a profile of any one.

Open with ?name=COMPANY to show that company's profile (links from postings and Contracts Ending Soon do).
"""

import streamlit as st

import competitors as comp
from awards import AwardsError
from clean import money
from company import load_profile
from competitors_ui import company_link, render_company
from history import ago
from ui import empty_state, page_header

page_header("Competitors", "Who wins federal contracts in your industry codes, and what any one company has won. "
            "Know who you're up against before you bid, or find a partner to team with.",
            eyebrow="Business development")

profile = load_profile()
picked = st.query_params.get("name")

# ---- Look up any company ----------------------------------------------------
with st.form("company_search", border=False):
    c1, c2 = st.columns([4, 1], vertical_alignment="bottom")
    typed = c1.text_input("Look up a company", value=picked or "", placeholder="Company name, e.g. the incumbent")
    if c2.form_submit_button("Look up", icon=":material/search:", width="stretch") and typed.strip():
        st.query_params["name"] = typed.strip()
        try:
            with st.spinner("Asking USAspending.gov (free, a few seconds)..."):
                comp.company(typed.strip(), profile)
        except AwardsError as e:
            st.error(str(e))
        st.rerun()

if picked:
    with st.container(border=True):
        render_company(picked, profile)
        if st.button("Close", type="tertiary", icon=":material/close:", key="close_company"):
            del st.query_params["name"]
            st.rerun()

# ---- Top companies in your codes --------------------------------------------
st.markdown("#### Top companies in your industry codes")
if not profile or not profile.get("naics_codes"):
    empty_state("Add your NAICS codes to your company profile to see who wins in your codes.",
                "views/profile.py", "Open your company profile", ":material/apartment:")
    st.stop()

small = st.segmented_control("Show", ["Small businesses", "All companies"], default="Small businesses",
                             key="comp_small") != "All companies"
saved = comp.cached_market(profile, small)
c1, c2 = st.columns([3, 1], vertical_alignment="center")
c1.caption(f"NAICS {', '.join(profile['naics_codes'])} · contract dollars over the last {comp.MARKET_YEARS} years · "
           "data from USAspending.gov" + (f" · checked {ago(saved['fetched_at'])}" if saved else ""))
if c2.button("Refresh" if saved else "Look them up", icon=":material/refresh:",
             type="secondary" if saved else "primary", key="market_btn"):
    try:
        with st.spinner("Asking USAspending.gov (free, a few seconds)..."):
            comp.market(profile, small, force=True)
        st.rerun()
    except AwardsError as e:
        st.error(str(e))

if not saved:
    st.markdown('<div class="cf-empty">Not looked up yet. Click <b>Look them up</b> (free, uses 1 of today\'s '
                'USAspending lookups; saved for a week).</div>', unsafe_allow_html=True)
    st.stop()

rows = saved["companies"]
if not rows:
    st.markdown('<div class="cf-empty">No contract spending found for your codes.</div>', unsafe_allow_html=True)
    st.stop()

top = rows[0]["amount"]
for i, r in enumerate(rows, 1):
    c1, c2, c3 = st.columns([0.4, 3.6, 2], vertical_alignment="center")
    c1.markdown(f"**{i}**")
    with c2:
        company_link(r["name"])
    c3.progress(min(1.0, r["amount"] / top) if top else 0.0, text=money(r["amount"]).replace("$", "\\$"))

with st.expander("How to use this"):
    st.markdown(
        "- **Size yourself up:** these are the companies agencies already trust with your kind of work.\n"
        "- **Team up:** a bigger company on this list may want a small business partner for set-aside work; "
        "a smaller one may want a partner with skills it lacks.\n"
        "- **Find openings:** open a company and look at *Ending in the next 12 months*. Those contracts may be "
        "bought again soon.\n"
        "- **Note:** amounts are obligated dollars in your codes over the period, from USAspending.gov. A company "
        "can appear under more than one name.")
st.caption(f"{'Small businesses only (as reported by the agency)' if small else 'All companies'}, ranked by contract "
           f"dollars in NAICS {', '.join(saved.get('naics', []))}. Click a name for its profile.")
