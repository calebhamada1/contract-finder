from datetime import date, timedelta

import streamlit as st

from company import STATES, load_profile, set_aside_codes
from db import get_conn
from queries import list_filters
from codes import notice_label
from ui import DETAIL_PAGE, NOTICE_TYPES, agency_short, page_header, short_date

page_header("All Postings", "Every posting pulled from SAM.gov. Click a row to open it.", eyebrow="Explore")

profile = load_profile()

with get_conn() as conn:
    last_pull = conn.execute("SELECT posted_from FROM pull_log ORDER BY id DESC LIMIT 1").fetchone()
    set_aside_options = [r[0] for r in conn.execute(
        "SELECT DISTINCT set_aside FROM opportunities WHERE set_aside IS NOT NULL ORDER BY 1")]

# ---- Filters -------------------------------------------------------------
WINDOWS = {"Latest pull": None, "Last 7 days": 7, "Last 30 days": 30, "Everything": 3650}
c1, c2, c3 = st.columns(3)
window = c1.selectbox("Posted", list(WINDOWS))
types = c2.multiselect("Notice types", NOTICE_TYPES, placeholder="All types")
naics_prefix = c3.text_input("NAICS starts with", placeholder="e.g. 5415").strip()

c4, c5, c6 = st.columns(3)
set_asides = c4.multiselect("Set-aside", set_aside_options, placeholder="Any")
states = c5.multiselect("State", list(STATES), format_func=lambda s: f"{STATES[s]} ({s})", placeholder="Any")
show_closed = st.toggle("Show closed", help="Include postings whose deadline has passed or that SAM marked inactive.")
only_eligible = c6.checkbox(
    "Only ones I qualify for", value=False, disabled=not profile,
    help="Uses the certifications in your company profile.",
)

if WINDOWS[window] is None:
    since = last_pull["posted_from"] if last_pull else str(date.today() - timedelta(days=1))
else:
    since = str(date.today() - timedelta(days=WINDOWS[window]))

sql = """
    SELECT o.*, m.fit_score FROM opportunities o
    LEFT JOIN matches m ON m.opportunity_id = o.notice_id AND m.company_id = ?
    WHERE substr(o.posted_date, 1, 10) >= ?
"""
sql += list_filters(show_closed=show_closed)
params: list = [profile["id"] if profile else -1, since]


def add_in(column: str, values: list) -> None:
    global sql
    sql += f" AND {column} IN ({','.join('?' for _ in values)})"
    params.extend(values)


if types:
    add_in("o.notice_type", types)
if set_asides:
    add_in("o.set_aside", set_asides)
if states:
    add_in("o.pop_state", states)
if naics_prefix:
    sql += " AND o.naics_code LIKE ?"
    params.append(naics_prefix + "%")
if only_eligible and profile:
    ok = sorted(set_aside_codes(profile["set_asides"]) | {"NONE"})
    sql += f" AND (o.set_aside_code IS NULL OR o.set_aside_code IN ({','.join('?' for _ in ok)}))"
    params.extend(ok)
sql += " ORDER BY o.posted_date DESC, m.fit_score DESC"

with get_conn() as conn:
    rows = conn.execute(sql, params).fetchall()

st.markdown(f"**{len(rows):,}** postings")

table = [
    {
        "Fit": r["fit_score"],
        "Title": r["title"],
        "Agency": agency_short(r),
        "Type": notice_label(r["notice_type"]),
        "NAICS": r["naics_code"],
        "Set-aside": r["set_aside"] or "",
        "State": r["pop_state"] or "",
        "Posted": short_date(r["posted_date"]),
        "Due": short_date(r["response_deadline"]),
    }
    for r in rows
]

event = st.dataframe(
    table,
    hide_index=True,
    width="stretch",
    height=600,
    on_select="rerun",
    selection_mode="single-row",
    column_config={
        "Fit": st.column_config.ProgressColumn("Fit", min_value=0, max_value=100, format="%d", width="small"),
        "Title": st.column_config.TextColumn(width="large"),
        "State": st.column_config.TextColumn(width="small"),
    },
)

if event.selection.rows:
    picked = rows[event.selection.rows[0]]
    st.switch_page(DETAIL_PAGE, query_params={"id": picked["notice_id"]})
