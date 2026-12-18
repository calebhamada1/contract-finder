import re
from datetime import datetime, timezone

import streamlit as st

from company import load_profile
from db import get_conn
from pipeline import statuses_for
from scoring import parse_deadline
from ui import NOTICE_TYPES, page_header, render_card

page_header("Search", 'Search every saved posting. Use quotes for an exact phrase, e.g. <b>"help desk" Navy</b>.', eyebrow="Explore")

profile = load_profile()

query = st.text_input("Search postings", placeholder='e.g. cybersecurity "zero trust"',
                      label_visibility="collapsed")
c1, c2, c3 = st.columns([2, 3, 2])
sort = c1.selectbox("Sort by", ["Best fit", "Newest", "Deadline soonest"])
types = c2.multiselect("Notice types", NOTICE_TYPES, placeholder="All types")
hide_closed = c3.checkbox("Hide past deadlines", value=True)

terms = [a or b for a, b in re.findall(r'"([^"]+)"|(\S+)', query)]
if not terms:
    st.info("Type words to search titles, descriptions, agencies, solicitation numbers and NAICS codes.")
    st.stop()

FIELDS = ["o.title", "o.description", "o.agency", "o.solicitation_number", "o.naics_code"]
sql = """
    SELECT o.*, m.fit_score, m.reasons FROM opportunities o
    LEFT JOIN matches m ON m.opportunity_id = o.notice_id AND m.company_id = ?
    WHERE 1=1
"""
params: list = [profile["id"] if profile else -1]
for term in terms:  # every term must appear somewhere
    sql += " AND (" + " OR ".join(f"COALESCE({f}, '') LIKE ?" for f in FIELDS) + ")"
    params += [f"%{term}%"] * len(FIELDS)
if types:
    sql += f" AND o.notice_type IN ({','.join('?' for _ in types)})"
    params += types

with get_conn() as conn:
    rows = conn.execute(sql, params).fetchall()

now = datetime.now(timezone.utc)
if hide_closed:
    rows = [r for r in rows if not ((d := parse_deadline(r["response_deadline"])) and d < now)]


def title_hits(r) -> int:
    t = (r["title"] or "").lower()
    return sum(term.lower() in t for term in terms)


far_future = datetime.max.replace(tzinfo=timezone.utc)
if sort == "Best fit":
    rows.sort(key=lambda r: (r["fit_score"] or 0, title_hits(r)), reverse=True)
elif sort == "Newest":
    rows.sort(key=lambda r: r["posted_date"] or "", reverse=True)
else:
    rows.sort(key=lambda r: parse_deadline(r["response_deadline"]) or far_future)

SHOW = 100
st.markdown(f"**{len(rows):,}** result{'s' if len(rows) != 1 else ''}"
            + (f", showing the top {SHOW}" if len(rows) > SHOW else ""))
if not profile:
    st.caption("Fill in your company profile to see a fit score for each result.")

saved = statuses_for(profile["id"]) if profile else {}
for r in rows[:SHOW]:
    t = (r["title"] or "").lower()
    found_in_title = [term for term in terms if term.lower() in t]
    note = f"Title contains: {', '.join(found_in_title)}" if found_in_title else "Matched in the description or other details"
    render_card(r, extra_line=note, company_id=profile["id"] if profile else None,
                status=saved.get(r["notice_id"]))
