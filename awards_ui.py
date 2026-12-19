"""Agency-wide award history on the posting page's Competition tab: who won work with this code at this agency."""

import html

import streamlit as st

import awards
from clean import money, nice_case
from codes import naics_label, psc_label


def signal_badge(summary: dict) -> str:
    label, color, _ = awards.SIGNALS[summary["signal"]]
    return f":{color}-badge[**{label}**]"


def _what(q: dict) -> str:
    code = naics_label(q["naics"]) if q["naics"] else psc_label(q["psc"])
    where = q["agency"] or "any agency"
    return f"{code} at {where}"


def render_award_history(opp) -> None:
    q = awards.query_for(opp)
    if not q:
        st.markdown('<div class="cf-empty">This posting has no industry or product code, so there\'s nothing '
                    'to compare it with.</div>', unsafe_allow_html=True)
        return

    summary = awards.cached(opp)
    if not summary:
        st.markdown(f'<div class="cf-empty">See who won contracts for <b>{html.escape(_what(q))}</b> in the last '
                    f'{awards.YEARS} years, for how much, and how crowded the field is. Data comes free from '
                    'USAspending.gov (one lookup, saved for two weeks).</div>', unsafe_allow_html=True)
        if st.button("Look up past awards", icon=":material/history_edu:", key="awards_btn"):
            try:
                with st.spinner("Asking USAspending.gov..."):
                    awards.lookup(opp)
                st.rerun()
            except awards.AwardsError as e:
                st.error(str(e))
        return

    label, _, explain = awards.SIGNALS[summary["signal"]]
    st.markdown(f"{signal_badge(summary)} &nbsp; {explain}")
    if summary["count"]:
        more = "+" if summary["more"] else ""
        c1, c2, c3 = st.columns(3)
        c1.metric("Awards found", f"{summary['count']}{more}")
        c2.metric("Different winners", f"{summary['winner_count']}{more}")
        c3.metric("Total value", money(summary["total"]) + more,
                  help="Sum of the largest awards found. Contract values include all options, so they can look big.")

        st.markdown("##### Top winners")
        st.dataframe(
            [{"Company": nice_case(w["name"]), "Won": money(w["total"]), "Awards": w["count"],
              "Latest start": w["last"] or ""} for w in summary["winners"]],
            hide_index=True, width="stretch")

        st.markdown("##### Biggest awards")
        for a in summary["top_awards"][:6]:
            title = nice_case(a["description"][:110]) or a["id"]
            link = f"[{a['id']}]({a['link']})" if a["link"] else a["id"]
            st.markdown(f"**{money(a['amount'])}** · {nice_case(a['winner'])} · started {a['start'] or '?'}  \n"
                        f"<span style='color:var(--cf-ink-2);font-size:0.85rem'>{html.escape(title)}</span> · {link}",
                        unsafe_allow_html=True)
    st.caption(f"Contracts for {_what(summary['query'])}, last {awards.YEARS} years, largest first. Source: "
               f"[USAspending.gov](https://www.usaspending.gov), looked up {summary['fetched_at'][:10]}. "
               "Past awards are a guide, not a forecast.")
    if st.button("Refresh", type="tertiary", icon=":material/refresh:", key="awards_refresh",
                 help="Look it up again (uses one USAspending lookup)"):
        try:
            with st.spinner("Asking USAspending.gov..."):
                awards.lookup(opp, force=True)
            st.rerun()
        except awards.AwardsError as e:
            st.error(str(e))
