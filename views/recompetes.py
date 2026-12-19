"""Contracts Ending Soon: past contracts in your industry codes whose work ends in the next year.

When a contract ends, the agency usually buys the same thing again (a "recompete"). Knowing months ahead
lets you meet the buyer, study the incumbent, and be ready before the posting appears on SAM.gov.
"""

import html
from datetime import date

import pandas as pd
import streamlit as st

import alerts
from awards import AwardsError
from company import load_profile
from history import ago
from ui import empty_state, page_header

page_header("Contracts Ending Soon",
            "Contracts in your industry codes that end in the next 12 months. The agency often buys the same "
            "work again, so this is your head start.", eyebrow="Business development")

profile = load_profile()
if not profile or not profile.get("naics_codes"):
    empty_state("Add your NAICS codes to your company profile first.", "views/profile.py",
                "Open your company profile", ":material/apartment:")
    st.stop()

lo, hi = alerts.size_range(profile)
saved = alerts.cached_recompetes(profile)


def refresh() -> None:
    try:
        with st.spinner("Asking USAspending.gov (free, about 10 seconds)..."):
            alerts.recompetes(profile, force=True)
        st.rerun()
    except AwardsError as e:
        st.error(str(e))


c1, c2 = st.columns([3, 1], vertical_alignment="center")
c1.caption(f"NAICS {', '.join(profile['naics_codes'])} · contracts sized ${lo / 1e6:,.2f}M to ${hi / 1e6:,.0f}M "
           "(change this with min/max contract size in your profile) · data from USAspending.gov"
           + (f" · checked {ago(saved['fetched_at'])}" if saved else ""))
if c2.button("Refresh" if saved else "Look them up", icon=":material/refresh:", type="secondary" if saved else "primary"):
    refresh()

if not saved:
    st.markdown('<div class="cf-empty">Not looked up yet. Click <b>Look them up</b> (free, uses 3 of today\'s '
                'USAspending lookups). The daily job also refreshes this list once a week.</div>',
                unsafe_allow_html=True)
    st.stop()

items = saved["items"]
if not items:
    st.markdown(f'<div class="cf-empty">None of the {saved.get("checked", 0)} active contracts we checked end in the '
                'next 12 months.</div>', unsafe_allow_html=True)
    st.stop()

today = date.today()
soon = sum(1 for i in items if (date.fromisoformat(i["end"]) - today).days <= 120)
total = sum(i["amount"] for i in items)
m1, m2, m3 = st.columns(3)
m1.metric("This year", len(items), help="Contracts ending in the next 12 months")
m2.metric("Next 4 months", soon, help="Ending within about 120 days: time to reach out now")
m3.metric("Value", f"${total / 1e9:,.1f}B" if total >= 1e9 else f"${total / 1e6:,.1f}M",
          help="Total value of these contracts")

agencies = sorted({i["agency"] for i in items})
pick = st.multiselect("Agency", agencies, placeholder="All agencies")
rows = [i for i in items if not pick or i["agency"] in pick]

df = pd.DataFrame([{
    "Ends": i["end"],
    "Months left": round((date.fromisoformat(i["end"]) - today).days / 30.4, 1),
    "Current holder": i["incumbent"],
    "Value": i["amount"],
    "Agency": i["agency"],
    "Office": i["office"],
    "What it's for": (i["description"] or "")[:160],
    "Details": i["link"],
} for i in rows])
st.dataframe(df, hide_index=True, width="stretch",
             column_config={
                 "Value": st.column_config.NumberColumn(format="$%,.0f"),
                 "Months left": st.column_config.NumberColumn(format="%.1f"),
                 "Details": st.column_config.LinkColumn(display_text="USAspending"),
                 "What it's for": st.column_config.TextColumn(width="large"),
             })

holders = sorted({i["incumbent"] for i in rows if i["incumbent"]})
if holders:
    c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
    who = c1.selectbox("Study a current holder", holders, index=None, placeholder="Pick a company",
                       help="See everything they've won: agencies, sizes, and their other contracts ending soon")
    if who:
        with c2:
            st.page_link("views/competitors.py", label=f"See what {who[:40]} has won", icon=":material/domain:",
                         query_params={"name": who})

with st.expander("How to use this list"):
    st.markdown(
        "- **4+ months out:** look up the office on SAM.gov and send the contracting officer a short capability "
        "statement. Ask whether they plan to recompete.\n"
        "- **Study the current holder:** pick them above to see everything they've won, or click USAspending "
        "for the full contract, its changes and its subcontractors. A big company may want a small business "
        "partner.\n"
        "- **Watch for a sources-sought notice:** agencies often post one a few months before the real "
        "solicitation. Answering it can shape the set-aside.\n"
        "- **Caveat:** contracts can be extended, and option years can push the end date out. Treat the date "
        "as a signal, not a promise.")
st.caption(f"Checked {saved.get('checked', 0)} contracts with activity in the last 13 months: the biggest in "
           "each of three size bands. "
           + html.escape("Very large contracts outside your size range are left out."))
