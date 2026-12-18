"""Pipeline: postings you're pursuing, as a board with one column per active stage.

Real drag-and-drop isn't practical in Streamlit, so each card has a status picker instead.
"Closing this week" is pinned at the top.
"""

import html
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

import outcomes
from company import load_profile
from export import pipeline_csv, pipeline_ics
from pipeline import ACTIVE, CLOSED, STATUS_ICONS, STATUSES, entries, remove, set_status
from scoring import days_until, parse_deadline
from ui import DETAIL_PAGE, agency_short, deadline_pill, empty_state, page_header, score_class, section, tidy_title, tiles

page_header("Pipeline", "Track the postings you're pursuing, from first look to win or loss.",
            eyebrow="Business development")

profile = load_profile()
if not profile:
    empty_state("Set up your company profile first.", "views/profile.py", "Set up your company profile",
                ":material/apartment:")
    st.stop()

cid = profile["id"]
now = datetime.now(timezone.utc)
active = entries(cid, ACTIVE)
closed = entries(cid, CLOSED)


def days_left(opp) -> int | None:
    d = parse_deadline(opp["response_deadline"])
    return days_until(d, now) if d else None


def move(notice_id: str, key: str) -> None:
    set_status(cid, notice_id, st.session_state[key])
    st.toast(f"Moved to {st.session_state[key]}.", icon=":material/swap_horiz:")


def status_picker(opp, label_visibility="collapsed") -> None:
    key = f"move_{opp['notice_id']}"
    st.selectbox(
        "Status", STATUSES, index=STATUSES.index(opp["status"]), key=key,
        format_func=lambda s: f"{STATUS_ICONS[s]} {s}", label_visibility=label_visibility,
        on_change=move, args=(opp["notice_id"], key),
    )


if not active and not closed and not entries(cid, ["Archived", "Deleted"]):
    empty_state("Your pipeline is empty. Click <b>Save</b> on any match or search result, or <b>Add to pipeline</b> "
                "on a posting's page, to start tracking it.", "views/matches.py", "Go to Today's Matches",
                ":material/target:")
    st.stop()

# ---- Counts --------------------------------------------------------------
won = sum(1 for o in closed if o["status"] == "Won")
lost = len(closed) - won
due_week = [o for o in active if (d := days_left(o)) is not None and 0 <= d <= 7]
overdue = [o for o in active if (d := days_left(o)) is not None and d < 0]

tiles([(s, sum(1 for o in active if o["status"] == s), None) for s in ACTIVE]
      + [("Won", won, None), ("Lost", lost, None),
         ("Win rate", f"{won / (won + lost):.0%}" if won + lost else "–", "Won out of everything decided (Won + Lost).")])

# ---- Closing this week (pinned) -----------------------------------------------
if due_week:
    section("Closing this week", len(due_week))
    with st.container(border=True):
        for o in sorted(due_week, key=days_left):
            st.markdown(f'<div class="cf-mini"><a class="cf-title" href="detail?id={o["notice_id"]}" target="_self">'
                        f'{html.escape(tidy_title(o["title"]))}</a> {deadline_pill(o["response_deadline"])}'
                        f'<div class="cf-meta">{html.escape(o["status"])}'
                        + (f' · Owner: {html.escape(o["owner"])}' if o["owner"] else "")
                        + '</div></div>', unsafe_allow_html=True)
if overdue:
    st.warning(f"{len(overdue)} active posting{'s' if len(overdue) != 1 else ''} passed the deadline. "
               "Move them to Won, Lost or Archived to keep the board clean.", icon=":material/schedule:")

# ---- Board ---------------------------------------------------------------
st.write("")
board = st.columns(len(ACTIVE), gap="medium")
for col, status in zip(board, ACTIVE):
    items = [o for o in active if o["status"] == status]
    with col:
        section(f"{STATUS_ICONS[status]} {status}", len(items))
        if not items:
            st.markdown('<div class="cf-empty">Nothing here yet.</div>', unsafe_allow_html=True)
        for o in items:
            with st.container(border=True):
                score = o["fit_score"]
                extra = []
                if o["owner"]:
                    extra.append(f"Owner: {html.escape(o['owner'])}")
                if o["due_date"]:
                    extra.append(f"Your due date: {o['due_date']}")
                st.markdown(
                    f'<div class="cf-mini" style="border:none;padding:0">'
                    f'<span class="cf-badge {"green" if score_class(score) == "high" else "amber" if score_class(score) == "mid" else "gray"}">'
                    f'Fit {score if score is not None else "–"}</span>'
                    f'{deadline_pill(o["response_deadline"])}<br>'
                    f'<a class="cf-title" href="detail?id={o["notice_id"]}" target="_self">{html.escape(tidy_title(o["title"]))}</a>'
                    f'<div class="cf-meta">{html.escape(agency_short(o))}'
                    + (("<br>" + " · ".join(extra)) if extra else "") + "</div></div>",
                    unsafe_allow_html=True)
                if o["notes"]:
                    note = o["notes"] if len(o["notes"]) <= 110 else o["notes"][:110] + "…"
                    st.caption(f":material/sticky_note_2: {note}")
                status_picker(o)

# ---- Closed and hidden ---------------------------------------------------
st.write("")
section("History")
tabs = st.tabs(["Won", "Lost", "Archived", "Deleted"])
for tab, status in zip(tabs, ["Won", "Lost", "Archived", "Deleted"]):
    with tab:
        items = entries(cid, [status])
        if not items:
            st.caption("Nothing here.")
        for o in items:
            c1, c2, c3 = st.columns([6, 2, 1]) if status == "Deleted" else (*st.columns([6, 2]), None)
            c1.page_link(DETAIL_PAGE, label=tidy_title(o["title"]), query_params={"id": o["notice_id"]})
            c1.caption(f"{agency_short(o)} · moved to {status} on {(o['moved_at'] or '')[:10]}")
            with c2:
                status_picker(o)
            if c3:
                c3.button("Remove", key=f"rm_{o['notice_id']}", help="Remove from the pipeline for good "
                          "(notes and history too). The posting itself stays in the database.",
                          on_click=remove, args=(cid, o["notice_id"]))

# ---- Track record --------------------------------------------------------------------
st.write("")
record = outcomes.track_record(cid)
section("Your track record", len(record["rows"]) or None)
if not record["rows"]:
    st.markdown('<div class="cf-empty">No results recorded yet. When you mark a posting Won, Lost or Archived, the '
                'posting page asks what happened. Over time this shows your win rate, where you win, and why '
                'you lose, and wins teach the fit score what work you\'re good at.</div>', unsafe_allow_html=True)
else:
    n = record["counts"]
    rate = f"{record['win_rate']:.0%}" if record["win_rate"] is not None else "–"
    tiles([("Win rate", rate, "Won out of bids with a result (Won + Lost)."),
           ("Won", f"{n.get('Won', 0)}", "Contracts won."),
           ("Value won", f"${record['won_value']:,.0f}", "Your price on the contracts you won."),
           ("Passed on", f"{n.get('No bid', 0)}", "Postings you decided not to bid.")])
    c1, c2 = st.columns(2, gap="large")
    with c1:
        st.markdown("**By agency**")
        st.dataframe(pd.DataFrame([{"Agency": a, "Won": v.get("Won", 0), "Lost": v.get("Lost", 0),
                                    "No bid": v.get("No bid", 0)} for a, v in sorted(record["by_agency"].items())]),
                     hide_index=True, width="stretch")
    with c2:
        if record["loss_reasons"]:
            st.markdown("**Why you lost**")
            st.markdown("  \n".join(f"{r}: **{k}**" for r, k in record["loss_reasons"]))
        if record["price_gap"] is not None:
            gap = record["price_gap"]
            st.markdown(f"When you lost and know both prices, you were on average **{abs(gap):.0%} "
                        f"{'above' if gap > 0 else 'below'}** the winning price.")
        if record["winners"]:
            st.markdown("**Who beat you:** " + ", ".join(html.escape(w) + (f" ({k})" if k > 1 else "")
                                                         for w, k in record["winners"]))
        if record["no_bid_reasons"]:
            st.markdown("**Why you passed:** " + ", ".join(f"{r} ({k})" for r, k in record["no_bid_reasons"]))
    with st.expander(f"All results ({len(record['rows'])})"):
        st.dataframe(pd.DataFrame([{
            "Posting": r["title"], "Result": r["outcome"], "Reason": r["reason"], "Your price": r["our_price"],
            "Winning price": r["winning_price"], "Winner": r["winner"], "Notes": r["notes"],
            "Recorded": (r["decided_at"] or "")[:10]} for r in record["rows"]]),
            hide_index=True, width="stretch",
            column_config={"Your price": st.column_config.NumberColumn(format="$%,.0f"),
                           "Winning price": st.column_config.NumberColumn(format="$%,.0f")})

st.write("")
c1, c2 = st.columns(2)
c1.download_button("Download pipeline (CSV)", pipeline_csv(cid), file_name="pipeline.csv", mime="text/csv",
                   icon=":material/download:", type="tertiary")
c2.download_button("Add deadlines to your calendar (.ics)", pipeline_ics(cid), file_name="contract-deadlines.ics",
                   mime="text/calendar", icon=":material/calendar_add_on:", type="tertiary",
                   help="Open the file to add every open pipeline deadline to Outlook, Google or Apple Calendar.")
