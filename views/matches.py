"""Today's Matches: the home dashboard. Understand your day in five seconds.

Number tiles, what's new since your last visit, your top 5 matches, what closes this week,
pipeline counts, saved-search alerts and a small map. Reads only; nothing paid runs here.
"""

import html
from collections import Counter

import plotly.graph_objects as go
import streamlit as st

import alerts
import state
from company import STATES, load_profile
from db import get_conn
from history import ago
from listing import Filters, count_since, run
from pipeline import ACTIVE, statuses_for
from queries import BIDDABLE_SQL, LATEST_SQL, OPEN_SQL
from ui import (agency_short, deadline_pill, empty_state, page_header, render_card, section, tiles,
                tidy_title)

profile = load_profile()
if not profile:
    page_header("Today's Matches", eyebrow="Explore")
    empty_state("Set up your company profile first. It takes about two minutes, and every posting is "
                "scored against it.", "views/profile.py", "Set up your company profile", ":material/apartment:")
    st.stop()

cid = profile["id"]
prev_visit = st.session_state.get("prev_visit")
MATCH = 50  # "a match" = fit score 50 or more
HOT = 90    # scores this high get their own alert at the top

with get_conn() as conn:
    last_pull = conn.execute("SELECT pulled_at FROM pull_log WHERE fetched IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    base = f"""FROM matches m JOIN opportunities o ON o.notice_id = m.opportunity_id
               WHERE m.company_id = ? AND {LATEST_SQL} AND {OPEN_SQL} AND {BIDDABLE_SQL}
                 AND COALESCE(m.eligible, 1) = 1 AND m.hidden_reason IS NULL
                 AND o.notice_id NOT IN (SELECT opportunity_id FROM feedback WHERE kind = 'not_for_me')"""
    open_matches = conn.execute(f"SELECT COUNT(*) {base} AND m.fit_score >= ?", (cid, MATCH)).fetchone()[0]
    closing = conn.execute(
        f"""SELECT o.*, m.fit_score {base} AND m.fit_score >= ? AND o.deadline_utc <= datetime('now', '+7 days')
            ORDER BY o.deadline_utc LIMIT 8""", (cid, MATCH)).fetchall()
    closing_total = conn.execute(
        f"SELECT COUNT(*) {base} AND m.fit_score >= ? AND o.deadline_utc <= datetime('now', '+7 days')",
        (cid, MATCH)).fetchone()[0]
    hot = conn.execute(f"""SELECT o.notice_id, o.title, m.fit_score {base} AND m.fit_score >= ?
                           ORDER BY m.fit_score DESC LIMIT 3""", (cid, HOT)).fetchall()
    new_matches = conn.execute(f"SELECT COUNT(*) {base} AND m.fit_score >= ? AND o.first_seen_at > ?",
                               (cid, MATCH, prev_visit or "9999")).fetchone()[0]
    new_postings = conn.execute(f"SELECT COUNT(*) FROM opportunities o WHERE o.first_seen_at > ? AND {LATEST_SQL}",
                                (prev_visit or "9999",)).fetchone()[0]
    map_rows = conn.execute(f"SELECT o.pop_state, COUNT(*) FROM opportunities o WHERE {LATEST_SQL} AND {OPEN_SQL} "
                            "AND o.pop_state IS NOT NULL GROUP BY 1").fetchall()

updated = ""
if last_pull:
    updated = f" · Updated {ago(last_pull['pulled_at'])}"
page_header("Today's Matches", f"Ranked for <b>{html.escape(profile['name'])}</b>{updated}", eyebrow="Explore")

# ---- What's new ---------------------------------------------------------------
if hot:
    links = " · ".join(f'<a href="detail?id={h["notice_id"]}" target="_self">{html.escape(tidy_title(h["title"])[:70])} '
                       f'({h["fit_score"]})</a>' for h in hot)
    st.markdown(f'<div class="cf-banner" style="border-color:var(--cf-good);background:var(--cf-good-soft)">'
                f'<b>Excellent fit{"s" if len(hot) > 1 else ""} ({HOT}+):</b> {links}</div>', unsafe_allow_html=True)
if prev_visit and (new_matches or new_postings):
    st.markdown(f'<div class="cf-banner">{new_matches:,} new match{"es" if new_matches != 1 else ""} '
                f'since your last visit ({ago(prev_visit)}), out of {new_postings:,} new postings.</div>',
                unsafe_allow_html=True)
elif not prev_visit:
    st.markdown('<div class="cf-banner">Welcome! Here are the best fits for your company right now.</div>',
                unsafe_allow_html=True)

# Changes to postings in your pipeline (amendments, moved deadlines...) until you mark them seen.
changes = alerts.tracked_changes(cid)
if changes:
    with st.container(border=True, key="tracked_changes"):
        st.markdown(f"**:material/notifications_active: Changes to postings you're tracking ({len(changes)})**")
        for c in changes[:8]:
            st.markdown(f'<div class="cf-mini"><a class="cf-title" href="detail?id={c["link_id"]}" target="_self">'
                        f'{html.escape(tidy_title(c["title"])[:80])}</a>'
                        f'<div class="cf-meta">{html.escape(c["text"])} · {html.escape(ago(c["changed_at"]))}</div></div>',
                        unsafe_allow_html=True)
        if st.button("Mark as seen", icon=":material/done_all:", type="tertiary", key="changes_seen"):
            alerts.mark_seen(cid)
            st.rerun()

# ---- Number tiles --------------------------------------------------------------
saved = statuses_for(cid)
active_count = sum(1 for s in saved.values() if s in ACTIVE)
tiles([("New since last visit", f"{new_matches:,}" if prev_visit else "–", "Matches that arrived since you last opened the site."),
       ("Open matches", f"{open_matches:,}", f"Fit score {MATCH}+, still open, and you're eligible."),
       ("Closing this week", f"{closing_total:,}", "Open matches due in the next 7 days."),
       ("In your pipeline", f"{active_count:,}", "Interested, Pending and Bidding.")], accent_first=bool(new_matches))

st.write("")
left, right = st.columns([2.1, 1], gap="large")

# ---- Top 5 -----------------------------------------------------------------------
with left:
    top, _ = run(Filters(min_score=MATCH, biddable_only=True, show_ineligible=False), cid, limit=5)
    section("Your top matches", open_matches)
    if not top:
        empty_state("No open matches right now. Add more keywords or NAICS codes to your profile, or check back "
                    "after tomorrow's update.", "views/profile.py", "Improve your profile", ":material/tune:")
    for opp in top:
        render_card(opp, company_id=cid, status=saved.get(opp["notice_id"]), prev_visit=prev_visit, key_prefix="top_")
    if open_matches > len(top):
        st.page_link("views/postings.py", label=f"See all {open_matches:,} matches", icon=":material/arrow_forward:",
                     query_params={"view": "matches"})

# ---- Right column: closing soon, pipeline, alerts, map ------------------------------
with right:
    section("Closing this week", closing_total)
    if not closing:
        empty_state("Nothing in your matches closes in the next 7 days.")
    with st.container(border=True) if closing else st.container():
        for o in closing:
            st.markdown(f'<div class="cf-mini"><a class="cf-title" href="detail?id={o["notice_id"]}" target="_self">'
                        f'{html.escape(tidy_title(o["title"])[:80])}</a> {deadline_pill(o["response_deadline"])}'
                        f'<div class="cf-meta">Fit {o["fit_score"]} · {html.escape(agency_short(o))}</div></div>',
                        unsafe_allow_html=True)

    st.write("")
    section("Pipeline")
    counts = Counter(saved.values())
    with st.container(border=True):
        st.markdown('<div class="cf-counts">' + "".join(
            f"<div><b>{counts.get(s, 0)}</b><span>{s}</span></div>" for s in ACTIVE) + "</div>",
            unsafe_allow_html=True)
        st.page_link("views/pipeline_board.py", label="Open the pipeline board", icon=":material/view_kanban:")

    ending = alerts.cached_recompetes(profile)   # saved list only; the page or daily job refreshes it
    if ending and ending["items"]:
        st.write("")
        section("Contracts ending soon", len(ending["items"]))
        with st.container(border=True):
            for e in ending["items"][:3]:
                st.markdown(f'<div class="cf-mini"><b>{html.escape(e["incumbent"][:40])}</b> · '
                            f'${e["amount"] / 1e6:,.1f}M<div class="cf-meta">{html.escape(e["agency"][:40])} · '
                            f'ends {e["end"]}</div></div>', unsafe_allow_html=True)
            st.page_link("views/recompetes.py", label="See contracts ending soon", icon=":material/event_repeat:")

    searches = state.saved_searches(cid)
    if searches:
        st.write("")
        section("Saved search alerts")
        with st.container(border=True):
            for s in searches:
                f = Filters(query=s["query"], types=s["filters"].get("types", []), show_ineligible=True)
                n = count_since(f, cid, s["last_viewed_at"])
                label = f"{s['name']}" + (f" · {n} new" if n else "")
                st.page_link("views/search.py", label=label, icon=":material/notifications:" if n else ":material/search:",
                             query_params={"saved": str(s["id"])})

    st.write("")
    section("Where the work is")
    by_state = {r[0]: r[1] for r in map_rows if r[0] in STATES}
    if by_state:
        codes = sorted(by_state)
        fig = go.Figure(go.Choropleth(
            locations=codes, z=[by_state[c] for c in codes], locationmode="USA-states",
            colorscale=[[0, "#cce3fd"], [0.5, "#338ced"], [1, "#0e3d7e"]], showscale=False,
            marker_line_color="#ffffff", marker_line_width=0.8,
            text=[f"{STATES[c]}: {by_state[c]:,} open postings" for c in codes], hovertemplate="%{text}<extra></extra>"))
        fig.update_geos(scope="usa", showlakes=False, bgcolor="#ffffff", landcolor="#f1f3f6", showland=True)
        fig.update_layout(height=190, margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="#ffffff", dragmode=False)
        st.plotly_chart(fig, config={"displayModeBar": False, "staticPlot": True}, width="stretch", key="mini_map")
    st.page_link("views/market.py", label="Explore the Market Map", icon=":material/map:")
