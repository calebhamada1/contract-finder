from datetime import date, datetime, timedelta, timezone

import streamlit as st

from company import load_profile
from db import get_conn
from pipeline import ACTIVE, statuses_for
from queries import list_filters
from scoring import days_until, parse_deadline
from ui import NOTICE_TYPES, page_header, render_card

profile = load_profile()
if not profile:
    page_header("Today's Matches", eyebrow="Explore")
    st.info("Fill in your company profile first. Matches are scored against it.")
    st.page_link("views/profile.py", label="Go to Company Profile", icon=":material/apartment:")
    st.stop()

with get_conn() as conn:
    last_pull = conn.execute(
        "SELECT pulled_at, posted_from FROM pull_log ORDER BY id DESC LIMIT 1"
    ).fetchone()

pulled = ""
if last_pull:
    pulled_local = datetime.fromisoformat(last_pull["pulled_at"]).replace(tzinfo=timezone.utc).astimezone()
    pulled = f" · Updated {pulled_local:%b %d, %I:%M %p}".replace(" 0", " ")
page_header("Today's Matches", f"Ranked for <b>{profile['name']}</b>{pulled}", eyebrow="Explore")

# ---- Filters (one row) -----------------------------------------------------
WINDOWS = {"Latest pull": None, "Last 7 days": 7, "Last 30 days": 30, "Everything": 3650}
c1, c2, c3, c4 = st.columns([2, 2, 3, 1.4])
window = c1.selectbox("Posted", list(WINDOWS))
min_score = c2.slider("Minimum fit score", 0, 100, 50, step=5)
types = c3.multiselect("Notice types", NOTICE_TYPES, placeholder="All types")
show_closed = c4.toggle("Show closed", help="Include postings whose deadline has passed or that SAM marked inactive.")
show_ineligible = c4.toggle("Show not eligible", help="Include postings set aside for a program you don't hold.")

if WINDOWS[window] is None:
    since = last_pull["posted_from"] if last_pull else str(date.today() - timedelta(days=1))
else:
    since = str(date.today() - timedelta(days=WINDOWS[window]))

sql = """
    SELECT o.*, m.fit_score, m.reasons
    FROM matches m JOIN opportunities o ON o.notice_id = m.opportunity_id
    WHERE m.company_id = ? AND m.fit_score >= ? AND substr(o.posted_date, 1, 10) >= ?
"""
sql += list_filters(show_closed=show_closed, biddable_only=True)
sql += " AND m.hidden_reason IS NULL"  # "never show me" rules from the profile
sql += " AND o.notice_id NOT IN (SELECT opportunity_id FROM feedback WHERE kind = 'not_for_me')"
if not show_ineligible:
    sql += " AND COALESCE(m.eligible, 1) = 1"
params: list = [profile["id"], min_score, since]
if types:
    sql += f" AND o.notice_type IN ({','.join('?' for _ in types)})"
    params += types
sql += " ORDER BY m.fit_score DESC, o.response_deadline ASC LIMIT 200"

with get_conn() as conn:
    rows = conn.execute(sql, params).fetchall()
    in_window = conn.execute(
        "SELECT COUNT(*) FROM opportunities WHERE substr(posted_date, 1, 10) >= ?", (since,)
    ).fetchone()[0]

# ---- Headline numbers ------------------------------------------------------
saved = statuses_for(profile["id"])
now = datetime.now(timezone.utc)
strong = sum(1 for r in rows if r["fit_score"] >= 70)
due_soon = sum(1 for r in rows if (d := parse_deadline(r["response_deadline"])) and 0 <= days_until(d, now) <= 7)
k1, k2, k3, k4 = st.columns(4)
k1.metric("Postings", f"{in_window:,}")
k2.metric("Matches", f"{len(rows):,}")
k3.metric("Strong", f"{strong:,}")
k4.metric("Saved", f"{sum(1 for s in saved.values() if s in ACTIVE):,}")
st.caption(f"Matches = fit score {min_score}+. Strong = 70+. Saved = open items in your pipeline."
           + (f" :material/schedule: {due_soon} matches are due within 7 days." if due_soon else ""))

st.write("")
if not rows:
    st.info("Nothing here yet. Try a lower minimum score, a longer time window, or add NAICS codes "
            "and keywords to your profile.")

for opp in rows:
    render_card(opp, company_id=profile["id"], status=saved.get(opp["notice_id"]))
