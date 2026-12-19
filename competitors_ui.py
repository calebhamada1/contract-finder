"""Screens for "who you're up against": the posting page's Competition tab and the company profile.

The data comes from competitors.py (USAspending, cached a week). Nothing here calls the API on page
load; lookups only run when you click.
"""

import html
from datetime import date

import streamlit as st

import competitors as comp
from awards import AwardsError
from clean import money, nice_case

COMPETITORS_PAGE = "views/competitors.py"
CONFIDENCE_COLORS = {"Named in the posting": "green", "Likely": "blue", "Possible": "orange"}


def company_link(name: str, label: str | None = None) -> None:
    """A link to the Competitors page with this company's profile open."""
    st.page_link(COMPETITORS_PAGE, label=label or nice_case(name), icon=":material/domain:",
                 query_params={"name": name}, help="See everything this company has won")


def _money(value) -> str:
    """money() for markdown: an escaped $ so two amounts on a line aren't read as a math formula."""
    return money(value).replace("$", "\\$")


def _md(text: str) -> str:
    """Escape what Streamlit markdown would read as math or formatting in USAspending text."""
    return html.escape(text or "").replace("$", "\\$").replace("*", "\\*").replace("_", "\\_")


def size_line(size: dict | None, scope: str, largest_only: bool = False) -> str:
    """'Typical size' sentence. largest_only: we only saw the biggest contracts (USAspending gives 100 at a
    time, biggest first), so the median is of those and says so."""
    if not size:
        return ""
    of = f"of the {size['n']} largest contracts" if largest_only else f"from {size['n']} contracts"
    label = "Size of the largest contracts" if largest_only else "Typical size"
    return (f"**{label} {scope}:** about {_money(size['median'])} (middle half {_money(size['low'])} to "
            f"{_money(size['high'])}, {of}). Contract values include all option years.")


def _award_line(a: dict) -> str:
    title = nice_case(a["description"][:110]) or a["id"]
    link = f"[{a['id']}]({a['link']})" if a.get("link") else a["id"]
    when = ""
    if a.get("end"):
        when = f"{'ended' if a['end'] < date.today().isoformat() else 'ends'} {a['end']}"
    where = f" · {a['state']}" if a.get("state") else ""
    return (f"**{_money(a['amount'])}** · {_md(nice_case(a['winner']))} · {when}{where}  \n"
            f"<span style='color:var(--cf-ink-2);font-size:0.85rem'>{html.escape(title)}</span> · {link}")


def _run(fn, *args, **kwargs) -> None:
    try:
        with st.spinner("Asking USAspending.gov (free, a few seconds)..."):
            fn(*args, **kwargs)
        st.rerun()
    except AwardsError as e:
        st.error(str(e))


def render_competition(opp, texts: dict | None = None) -> None:
    """Who holds this work now, who else wins it, and what it's worth."""
    q = comp.similar_query(opp)
    if not q:
        st.markdown('<div class="cf-empty">This posting has no industry or product code, so there\'s nothing to '
                    'compare it with.</div>', unsafe_allow_html=True)
        return
    s = comp.cached_for_posting(opp)
    if not s:
        where = f" in {q['state']}" if q.get("state") else ""
        st.markdown('<div class="cf-empty">Find out <b>who holds this work now</b> (the incumbent), who else wins '
                    f'contracts like it{html.escape(where)}, and what they\'re usually worth. Checks the posting '
                    'text for a named incumbent or contract number too. Free from USAspending.gov, saved for a '
                    'week.</div>', unsafe_allow_html=True)
        if st.button("Look up the competition", icon=":material/groups:", key="comp_btn", type="primary"):
            _run(comp.for_posting, opp, texts=texts)
        return

    scope = f"in {s['query']['state']}" if s["query"].get("state") else "nationwide"
    agency = s["query"].get("agency") or "any agency"

    # 1. The incumbent
    inc = comp.likely_incumbent(s)
    with st.container(border=True, key="incumbent_card"):
        st.markdown('<div class="cf-rail-label">Likely incumbent</div>', unsafe_allow_html=True)
        if inc:
            color = CONFIDENCE_COLORS.get(inc["confidence"], "gray")
            st.markdown(f"### {_md(nice_case(inc['winner']))}")
            st.markdown(f":{color}-badge[**{inc['confidence']}**] &nbsp; " + _md("; ".join(inc.get("why") or [])))
            st.markdown(_award_line(inc), unsafe_allow_html=True)
            company_link(inc["winner"], "See what they've won")
            if inc["confidence"] != "Named in the posting":
                st.caption("A best guess from past contracts with matching words, office, end date and place. "
                           "Confirm it before you rely on it: ask the contracting officer, or check the award "
                           "notice on SAM.gov.")
        else:
            st.markdown("No past contract lines up closely with this posting. It may be new work, or it was "
                        "bought under a different code or wording.")
        for m in s.get("mentions") or []:
            st.markdown(f":green[:material/format_quote:] *\u201c{_md(m['quote'][:400])}\u201d*  \n"
                        f":gray[From {_md(m['source'])}]")

    if len(s.get("candidates") or []) > 1:
        with st.expander("Other possible incumbents"):
            for a in s["candidates"][1:]:
                st.markdown(_award_line(a) + f"  \n:gray[{_md('; '.join(a['why']))}]", unsafe_allow_html=True)

    # 2. Who wins this work
    st.markdown(f"##### Who wins contracts like this {html.escape(scope)}")
    if not s["count"]:
        st.markdown(f"No contracts found for these words and this code at {_md(agency)} in the last "
                    f"{comp.SIMILAR_YEARS} years.")
    else:
        more = "+" if s["more"] else ""
        c1, c2, c3 = st.columns(3)
        c1.metric("Similar contracts", f"{s['count']}{more}")
        c2.metric("Different winners", f"{s['winner_count']}{more}")
        c3.metric("Top winner's share", f"{round(s['top_share'] * 100)}%",
                  help="Share of the money that went to the biggest winner. Over 50% means one company dominates.")
        line = size_line(s.get("size"), scope, largest_only=s["more"])
        if line:
            st.markdown(line)
        for i, w in enumerate(s["winners"][:6]):
            c1, c2 = st.columns([3, 2], vertical_alignment="center")
            with c1:
                company_link(w["name"])
            c2.markdown(f"{_money(w['total'])} · {w['count']} contract{'s' if w['count'] != 1 else ''}")
    kw = ", ".join(s.get("keywords") or []) or "none"
    st.caption(f"Contracts at {agency} {scope} with activity in the last {comp.SIMILAR_YEARS} years, matching the "
               f"posting's code and any of these title words: {kw}. Largest first. Source: "
               f"[USAspending.gov](https://www.usaspending.gov), looked up {s['fetched_at'][:10]}.")
    if st.button("Refresh", type="tertiary", icon=":material/refresh:", key="comp_refresh",
                 help="Look it up again (uses one or two USAspending lookups)"):
        _run(comp.for_posting, opp, force=True, texts=texts)


def render_company(name: str, profile: dict | None) -> None:
    """One company's federal contracts: how much, where, and what's ending soon."""
    s = comp.cached_company(name, profile)
    if not s:
        st.markdown(f'<div class="cf-empty">Look up what <b>{html.escape(nice_case(name))}</b> has won in the last '
                    f'{comp.MARKET_YEARS} years: total, agencies, typical size, and contracts ending soon (your '
                    'chance to compete for their work). Free from USAspending.gov.</div>', unsafe_allow_html=True)
        if st.button("Look them up", icon=":material/search:", type="primary", key="company_btn"):
            _run(comp.company, name, profile)
        return

    st.markdown(f"### {_md(nice_case(s['name']))}")
    bits = [f"UEI {s['uei']}" if s.get("uei") else "", f"[Full profile on USAspending]({s['link']})" if s.get("link") else ""]
    st.caption(" · ".join(b for b in bits if b))
    if not s["count"]:
        st.info(f"No contracts found for \u201c{name}\u201d in the last {comp.MARKET_YEARS} years. Try a shorter "
                "or different spelling of the name.")
        return
    more = "+" if s["more"] else ""
    yours = s["in_your_codes"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Contracts", f"{s['count']}{more}")
    c2.metric("Total value", money(s["total"]) + more)
    c3.metric("In your codes", yours["count"],
              help=f"{money(yours['total'])} in contracts under your industry codes" if yours["count"] else
              "None of their contracts use your industry codes")
    c4.metric("Ending in 12 months", len(s["ending_soon"]))
    if s.get("size"):
        st.markdown(size_line(s["size"], "for them", largest_only=s["more"]))
    if s.get("other_names"):
        st.caption("Also listed as: " + ", ".join(nice_case(n) for n in s["other_names"]))

    left, right = st.columns(2, gap="large")
    with left:
        st.markdown("##### Where they win")
        st.markdown("  \n".join(f"**{_money(g['total'])}** · {_md(g['agency'])} "
                                 f":gray[({g['count']} contract{'s' if g['count'] != 1 else ''})]"
                                 for g in s["agencies"]))
    with right:
        st.markdown("##### Ending in the next 12 months")
        if s["ending_soon"]:
            st.caption("When these end, the agency may buy again: a chance to compete or to team with them.")
            for a in s["ending_soon"][:5]:
                st.markdown(_award_line(a), unsafe_allow_html=True)
        else:
            st.caption("None of their contracts end in the next 12 months.")

    with st.expander(f"Biggest contracts ({min(len(s['top_awards']), 12)})"):
        for a in s["top_awards"]:
            st.markdown(_award_line(a), unsafe_allow_html=True)
    st.caption(f"Their {s['count']}{more} largest contracts with activity in the last {comp.MARKET_YEARS} years "
               f"(searched for \u201c{_md(s.get('searched') or name)}\u201d). Source: "
               f"[USAspending.gov](https://www.usaspending.gov), looked up {s['fetched_at'][:10]}.")
    if st.button("Refresh", type="tertiary", icon=":material/refresh:", key="company_refresh"):
        _run(comp.company, name, profile, force=True)
