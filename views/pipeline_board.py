from datetime import datetime, timezone

import streamlit as st

from company import load_profile
from pipeline import ACTIVE, CLOSED, STATUS_ICONS, STATUSES, entries, remove, set_status
from scoring import days_until, parse_deadline
from ui import DETAIL_PAGE, agency_short, deadline_text, page_header, score_badge

page_header("Pipeline", "Track the postings you're pursuing, from first look to win or loss.", eyebrow="Business development")

profile = load_profile()
if not profile:
    st.info("Fill in your company profile first.")
    st.page_link("views/profile.py", label="Go to Company Profile", icon=":material/apartment:")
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


def status_picker(opp, label_visibility="collapsed") -> None:
    key = f"move_{opp['notice_id']}"
    st.selectbox(
        "Status", STATUSES, index=STATUSES.index(opp["status"]), key=key,
        format_func=lambda s: f"{STATUS_ICONS[s]} {s}", label_visibility=label_visibility,
        on_change=move, args=(opp["notice_id"], key),
    )


# ---- Summary -------------------------------------------------------------
if not active and not closed and not entries(cid, ["Archived", "Deleted"]):
    st.info("Your pipeline is empty. Click Save to pipeline on any match or search result, or on a posting's page, to start tracking it.")
    st.page_link("views/matches.py", label="Go to Today's Matches", icon=":material/target:")
    st.stop()

won = sum(1 for o in closed if o["status"] == "Won")
lost = len(closed) - won
due_week = [o for o in active if (d := days_left(o)) is not None and 0 <= d <= 7]
overdue = [o for o in active if (d := days_left(o)) is not None and d < 0]

cols = st.columns(6)
for col, status in zip(cols, ACTIVE):
    col.metric(status, sum(1 for o in active if o["status"] == status))
cols[3].metric("🏆 Won", won)
cols[4].metric("❌ Lost", lost)
cols[5].metric("Win rate", f"{won / (won + lost):.0%}" if won + lost else "–",
               help="Won out of everything decided (Won + Lost).")

if due_week:
    with st.container(border=True):
        st.markdown(f"**⏰ Due in the next 7 days ({len(due_week)})**")
        for o in sorted(due_week, key=days_left):
            d = days_left(o)
            when = "today" if d == 0 else f"in {d} day{'s' if d != 1 else ''}"
            st.page_link(DETAIL_PAGE, label=f"{o['title']}: due {when} ({o['status']})",
                         query_params={"id": o["notice_id"]})
if overdue:
    st.warning(f"{len(overdue)} active posting{'s' if len(overdue) != 1 else ''} "
               "passed the deadline. Move them to Won, Lost or Archived to keep the board clean.")

# ---- Board ---------------------------------------------------------------
st.subheader("Board")
board = st.columns(len(ACTIVE))
for col, status in zip(board, ACTIVE):
    items = [o for o in active if o["status"] == status]
    with col:
        st.markdown(f"**{status}** · {len(items)}")
        if not items:
            st.caption("Nothing here.")
        for o in items:
            with st.container(border=True):
                st.page_link(DETAIL_PAGE, label=f"**{o['title']}**", query_params={"id": o["notice_id"]})
                d = days_left(o)
                warn = "⚠️ " if d is not None and d <= 3 else ""
                st.caption(f"{score_badge(o['fit_score'])}  {agency_short(o)}  \n"
                           f"{warn}{deadline_text(o['response_deadline'])}")
                if o["notes"]:
                    note = o["notes"] if len(o["notes"]) <= 120 else o["notes"][:120] + "…"
                    st.markdown(f"📝 _{note}_")
                status_picker(o)

# ---- Closed and hidden ---------------------------------------------------
st.subheader("History")
tabs = st.tabs(["Won", "Lost", "Archived", "Deleted"])
for tab, status in zip(tabs, ["Won", "Lost", "Archived", "Deleted"]):
    with tab:
        items = entries(cid, [status])
        if not items:
            st.caption("Nothing here.")
        for o in items:
            c1, c2, c3 = st.columns([6, 2, 1]) if status == "Deleted" else (*st.columns([6, 2]), None)
            c1.page_link(DETAIL_PAGE, label=o["title"], query_params={"id": o["notice_id"]})
            c1.caption(f"{agency_short(o)} · moved to {status} on {o['moved_at'][:10]}")
            with c2:
                status_picker(o)
            if c3:
                c3.button("Remove", key=f"rm_{o['notice_id']}", help="Remove from the pipeline for good "
                          "(notes and history too). The posting itself stays in the database.",
                          on_click=remove, args=(cid, o["notice_id"]))
