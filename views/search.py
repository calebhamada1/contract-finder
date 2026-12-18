"""Search every saved posting, with highlighted matches and named saved searches (alerts)."""

import streamlit as st

import state
from company import load_profile
from list_ui import active_chips, results, sidebar_filters
from listing import Filters, count_since, terms
from ui import page_header

P = "sr_"
profile = load_profile()
cid = profile["id"] if profile else None

page_header("Search", 'Search titles, descriptions, agencies, solicitation numbers and codes. '
            'Use quotes for an exact phrase, e.g. <b>"help desk" Navy</b>.', eyebrow="Explore")

# Opening a saved search (from here or the dashboard) fills in its words and marks it viewed.
saved_id = st.query_params.get("saved")
if saved_id and st.session_state.get(P + "loaded") != saved_id and cid:
    match = next((s for s in state.saved_searches(cid) if str(s["id"]) == saved_id), None)
    if match:
        st.session_state[P + "query"] = match["query"]
        st.session_state[P + "types"] = match["filters"].get("types", [])
        state.mark_viewed(match["id"])
    st.session_state[P + "loaded"] = saved_id

query = st.text_input("Search postings", key=P + "query", placeholder='e.g. cybersecurity "zero trust"',
                      label_visibility="collapsed", icon=":material/search:")
f = sidebar_filters(P)
f.query = query

# ---- Saved searches -------------------------------------------------------------
searches = state.saved_searches(cid) if cid else []
if searches:
    with st.container(horizontal=True, gap="small"):
        for s in searches:
            n = count_since(Filters(query=s["query"], types=s["filters"].get("types", [])), cid, s["last_viewed_at"])
            st.page_link("views/search.py", label=f"{s['name']}" + (f" · {n} new" if n else ""),
                         icon=":material/notifications_active:" if n else ":material/bookmark:",
                         query_params={"saved": str(s["id"])})

if cid and terms(query):
    with st.popover("Save this search", icon=":material/bookmark_add:"):
        name = st.text_input("Name", value=query[:40], key=P + "save_name")
        if st.button("Save", type="primary", key=P + "save_btn"):
            state.save_search(cid, name, query, {"types": f.types})
            st.toast(f'Saved "{name}". New results will show as alerts on Today\'s Matches.',
                     icon=":material/bookmark_added:")
            st.rerun()
    if searches:
        with st.expander("Manage saved searches"):
            for s in searches:
                c1, c2, c3 = st.columns([4, 2, 1], vertical_alignment="center")
                c1.markdown(f"**{s['name']}** · `{s['query']}`")
                on = c2.toggle("In email digest", value=bool(s["in_digest"]), key=f"{P}dig_{s['id']}")
                if on != bool(s["in_digest"]):
                    state.set_in_digest(s["id"], on)
                    st.toast("Digest setting saved.")
                if c3.button("Delete", key=f"{P}del_{s['id']}", type="tertiary"):
                    state.delete_search(s["id"])
                    st.toast(f'Deleted "{s["name"]}".')
                    st.rerun()

words = terms(query)
if not words:
    st.markdown('<div class="cf-empty">Type words above to search. Every word must appear somewhere in the '
                'posting. Tip: save a search to get an alert when new postings match it.</div>',
                unsafe_allow_html=True)
    st.stop()

state.count("search")
active_chips(P)


def where_found(r) -> str:
    t = (r["title"] or "").lower()
    hits = [w for w in words if w.lower() in t]
    return f"Title contains: {', '.join(hits)}" if hits else "Matched in the description or other details"


results(P, f, "No postings contain all of those words. Try fewer words, or turn on <b>Show closed</b>.",
        words=words, extra_line=where_found)
