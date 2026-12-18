"""The list layout shared by All Postings and Search.

Filters sit in the left rail, active filters show as removable chips above the results,
then "Showing 1-25 of 312 · Sort by", the results, and a "Load more" button.
"""

import json

import streamlit as st

from clean import agency_name
from codes import all_naics, all_psc, notice_label
from company import STATES, load_profile
from listing import SORTS, Filters, options, run, terms
from pipeline import statuses_for
from ui import DETAIL_PAGE, agency_short, empty_state, filter_chips, render_card, results_header, short_date

PAGE_SIZE = 25
POSTED = {"Any time": None, "Last day": 1, "Last 7 days": 7, "Last 30 days": 30}
DUE = {"Any time": None, "3 days": 3, "7 days": 7, "14 days": 14, "30 days": 30}


def _defaults(matches_view: bool) -> dict:
    return {"types": [], "set_asides": [], "agencies": [], "states": [], "naics": [], "psc": [],
            "posted": "Any time", "due": "Any time", "min_score": 50 if matches_view else 0,
            "closed": False, "ineligible": not matches_view, "sort": "Best fit"}


def sidebar_filters(p: str, matches_view: bool = False) -> Filters:
    """Draw the filter rail. p is a key prefix so each page keeps its own filters."""
    defaults = _defaults(matches_view)
    for k, v in defaults.items():
        st.session_state.setdefault(p + k, v)
    opts = options()
    naics, psc = all_naics(), all_psc()
    sa_names = dict(opts["set_asides"])

    with st.sidebar:
        st.markdown("**Filters**")
        st.slider("Minimum fit score", 0, 100, step=5, key=p + "min_score")
        st.multiselect("Notice type", opts["types"], key=p + "types", format_func=notice_label, placeholder="Any")
        st.multiselect("Set-aside", ["NONE"] + list(sa_names), key=p + "set_asides", placeholder="Any",
                       format_func=lambda c: "Open to all (no set-aside)" if c == "NONE" else sa_names.get(c, c))
        st.multiselect("Agency", opts["agencies"], key=p + "agencies", format_func=agency_name, placeholder="Any")
        st.multiselect("State", list(STATES), key=p + "states", format_func=lambda s: f"{STATES[s]} ({s})",
                       placeholder="Any")
        st.multiselect("Industry (NAICS)", list(naics), key=p + "naics", placeholder="Type a word or code",
                       format_func=lambda c: f"{c} {naics.get(c, '')}")
        st.multiselect("Product/service (PSC)", list(psc), key=p + "psc", placeholder="Type a word or code",
                       format_func=lambda c: f"{c} {psc.get(c, '')}")
        st.selectbox("Posted", list(POSTED), key=p + "posted")
        st.selectbox("Due within", list(DUE), key=p + "due")
        st.toggle("Show closed", key=p + "closed", help="Deadline passed, or SAM marked it inactive.")
        st.toggle("Show not eligible", key=p + "ineligible", help="Set aside for a program you don't hold.")

    g = lambda k: st.session_state[p + k]  # noqa: E731
    return Filters(types=g("types"), set_asides=g("set_asides"), agencies=g("agencies"), states=g("states"),
                   naics=g("naics"), psc=g("psc"), posted_days=POSTED[g("posted")], due_days=DUE[g("due")],
                   min_score=g("min_score"), show_closed=g("closed"), show_ineligible=g("ineligible"),
                   sort=g("sort"))


def active_chips(p: str, matches_view: bool = False) -> None:
    """Removable chips for every filter that isn't at its default."""
    d = _defaults(matches_view)
    ss = st.session_state
    naics, psc = all_naics(), all_psc()
    chips = []
    if ss[p + "min_score"] != d["min_score"]:
        chips.append((f"Fit {ss[p + 'min_score']}+", p + "min_score", d["min_score"]))
    for k, name in (("types", None), ("set_asides", None), ("agencies", None), ("states", None),
                    ("naics", "NAICS"), ("psc", "PSC")):
        vals = ss[p + k]
        if vals:
            if k == "types":
                text = ", ".join(notice_label(v) for v in vals)
            elif k == "agencies":
                text = ", ".join(agency_name(v) for v in vals)
            elif k == "set_asides":
                text = ", ".join("Open to all" if v == "NONE" else v for v in vals)
            elif k == "naics":
                text = ", ".join(f"{v} {naics.get(v, '')}".strip() for v in vals)
            elif k == "psc":
                text = ", ".join(f"{v} {psc.get(v, '')}".strip() for v in vals)
            else:
                text = ", ".join(vals)
            if len(text) > 40:
                text = text[:38] + "…"
            chips.append(((f"{name}: " if name else "") + text, p + k, []))
    if ss[p + "posted"] != "Any time":
        chips.append((f"Posted: {ss[p + 'posted'].lower()}", p + "posted", "Any time"))
    if ss[p + "due"] != "Any time":
        chips.append((f"Due within {ss[p + 'due']}", p + "due", "Any time"))
    if ss[p + "closed"] != d["closed"]:
        chips.append(("Including closed", p + "closed", d["closed"]))
    if ss[p + "ineligible"] != d["ineligible"]:
        chips.append(("Including not eligible" if ss[p + "ineligible"] else "Hiding not eligible",
                      p + "ineligible", d["ineligible"]))
    filter_chips(chips)


def results(p: str, f: Filters, empty_message: str, words: list[str] | None = None,
            extra_line=None, allow_table: bool = True) -> None:
    """Results header with sort, the list, and Load more."""
    profile = load_profile()
    cid = profile["id"] if profile else -1
    signature = json.dumps(f.__dict__, sort_keys=True, default=str)
    if st.session_state.get(p + "sig") != signature:  # filters changed: start from the first page again
        st.session_state[p + "sig"] = signature
        st.session_state[p + "limit"] = PAGE_SIZE
    limit = st.session_state.setdefault(p + "limit", PAGE_SIZE)

    rows, total = run(f, cid, limit=limit)
    head_l, head_r = st.columns([3, 1.3], vertical_alignment="center")
    with head_l:
        if total:
            results_header(1, len(rows), total)
    sort_cols = head_r.columns([1, 1]) if allow_table else [head_r]
    sort_cols[0].selectbox("Sort by", list(SORTS), key=p + "sort", label_visibility="collapsed")
    table = allow_table and sort_cols[1].toggle("Table", key=p + "table", help="Show results as a table")

    if not rows:
        empty_state(empty_message)
        return

    if table:
        data = [{"Fit": r["fit_score"], "Title": r["title"], "Agency": agency_short(r),
                 "Type": notice_label(r["notice_type"]), "NAICS": r["naics_code"], "Set-aside": r["set_aside"] or "",
                 "State": r["pop_state"] or "", "Posted": short_date(r["posted_date"]),
                 "Due": short_date(r["response_deadline"])} for r in rows]
        event = st.dataframe(data, hide_index=True, width="stretch", height=560, on_select="rerun",
                             selection_mode="single-row", key=p + "grid",
                             column_config={"Fit": st.column_config.ProgressColumn("Fit", min_value=0, max_value=100,
                                                                                   format="%d", width="small"),
                                            "Title": st.column_config.TextColumn(width="large")})
        if event.selection.rows:
            st.switch_page(DETAIL_PAGE, query_params={"id": rows[event.selection.rows[0]]["notice_id"]})
    else:
        saved = statuses_for(cid) if profile else {}
        prev = st.session_state.get("prev_visit")
        for r in rows:
            render_card(r, extra_line=extra_line(r) if extra_line else None,
                        company_id=cid if profile else None, status=saved.get(r["notice_id"]),
                        prev_visit=prev, words=words, compact=True, key_prefix=p)

    if len(rows) < total:
        def more():
            st.session_state[p + "limit"] += PAGE_SIZE
        st.button(f"Load {min(PAGE_SIZE, total - len(rows))} more", on_click=more, icon=":material/expand_more:",
                  key=p + "more", width="stretch")
