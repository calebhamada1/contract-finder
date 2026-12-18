"""One place that turns filter choices into a database query.

All Postings, Search, saved-search alerts and the email digest all use this, so a filter
means the same thing everywhere. Pages only read here; nothing is written.
"""

import re
from dataclasses import dataclass, field

from db import get_conn, init_db
from queries import list_filters

SORTS = {
    "Best fit": "COALESCE(m.fit_score, -1) DESC, COALESCE(o.deadline_utc, '9999') ASC",
    "Newest": "o.posted_date DESC, COALESCE(m.fit_score, -1) DESC",
    "Deadline soonest": "COALESCE(o.deadline_utc, '9999') ASC, COALESCE(m.fit_score, -1) DESC",
}
SEARCH_FIELDS = ["o.title", "o.description", "o.agency", "o.solicitation_number", "o.naics_code", "o.psc_code"]
# Top-level department: the part of SAM's agency path before the first dot.
DEPT_SQL = "substr(o.agency, 1, instr(o.agency || '.', '.') - 1)"


@dataclass
class Filters:
    query: str = ""
    naics: list[str] = field(default_factory=list)       # prefixes, e.g. "5415"
    psc: list[str] = field(default_factory=list)         # prefixes, e.g. "53"
    set_asides: list[str] = field(default_factory=list)  # SAM codes; "NONE" = open to all
    agencies: list[str] = field(default_factory=list)    # top-level departments, as SAM writes them
    states: list[str] = field(default_factory=list)
    types: list[str] = field(default_factory=list)       # SAM notice types
    posted_days: int | None = None                       # posted in the last N days
    due_days: int | None = None                          # due within N days
    min_score: int = 0
    show_closed: bool = False
    show_ineligible: bool = True
    show_hidden: bool = False                            # postings hidden by "never show" / "Not for me"
    biddable_only: bool = False
    sort: str = "Best fit"


def terms(query: str) -> list[str]:
    """'cyber "zero trust"' -> ['cyber', 'zero trust'] (quotes keep a phrase together)."""
    return [a or b for a, b in re.findall(r'"([^"]+)"|(\S+)', query or "")]


def _in(column: str, values: list, params: list) -> str:
    params.extend(values)
    return f" AND {column} IN ({','.join('?' for _ in values)})"


def _prefixes(column: str, values: list, params: list) -> str:
    params.extend(f"{v}%" for v in values)
    return " AND (" + " OR ".join(f"{column} LIKE ?" for _ in values) + ")"


def where(f: Filters, company_id: int) -> tuple[str, list]:
    """FROM + WHERE for these filters, and its parameters."""
    params: list = [company_id]
    sql = """FROM opportunities o
             LEFT JOIN matches m ON m.opportunity_id = o.notice_id AND m.company_id = ?
             WHERE 1=1"""
    sql += list_filters(show_closed=f.show_closed, biddable_only=f.biddable_only)
    for term in terms(f.query):  # every term must appear somewhere
        sql += " AND (" + " OR ".join(f"COALESCE({c}, '') LIKE ?" for c in SEARCH_FIELDS) + ")"
        params += [f"%{term}%"] * len(SEARCH_FIELDS)
    if f.naics:
        sql += _prefixes("o.naics_code", f.naics, params)
    if f.psc:
        sql += _prefixes("o.psc_code", f.psc, params)
    if f.set_asides:
        codes = [c for c in f.set_asides if c != "NONE"]
        clauses = []
        if codes:
            clauses.append(f"o.set_aside_code IN ({','.join('?' for _ in codes)})")
            params.extend(codes)
        if "NONE" in f.set_asides:
            clauses.append("(o.set_aside_code IS NULL OR o.set_aside_code = 'NONE')")
        sql += " AND (" + " OR ".join(clauses) + ")"
    if f.agencies:
        sql += _in(DEPT_SQL, f.agencies, params)
    if f.states:
        sql += _in("o.pop_state", f.states, params)
    if f.types:
        sql += _in("o.notice_type", f.types, params)
    if f.posted_days:
        sql += " AND substr(o.posted_date, 1, 10) >= date('now', 'localtime', ?)"
        params.append(f"-{int(f.posted_days)} days")
    if f.due_days:
        sql += " AND o.deadline_utc IS NOT NULL AND o.deadline_utc <= datetime('now', ?)"
        params.append(f"+{int(f.due_days)} days")
    if f.min_score:
        sql += " AND COALESCE(m.fit_score, 0) >= ?"
        params.append(int(f.min_score))
    if not f.show_ineligible:
        sql += " AND COALESCE(m.eligible, 1) = 1"
    if not f.show_hidden:
        sql += " AND m.hidden_reason IS NULL AND o.notice_id NOT IN " \
               "(SELECT opportunity_id FROM feedback WHERE kind = 'not_for_me')"
    return sql, params


def run(f: Filters, company_id: int, limit: int = 25, offset: int = 0) -> tuple[list, int]:
    """(rows for this page, total matching)."""
    init_db()
    body, params = where(f, company_id)
    order = SORTS.get(f.sort, SORTS["Best fit"])
    with get_conn() as conn:
        total = conn.execute(f"SELECT COUNT(*) {body}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT o.*, m.fit_score, m.reasons, m.breakdown, m.eligible, m.ineligible_reason {body} "
            f"ORDER BY {order} LIMIT ? OFFSET ?", params + [limit, offset]).fetchall()
    return rows, total


def count_since(f: Filters, company_id: int, since: str | None) -> int:
    """How many results first arrived after `since` (for saved-search alerts)."""
    init_db()
    body, params = where(f, company_id)
    if since:
        body += " AND o.first_seen_at > ?"
        params.append(since)
    with get_conn() as conn:
        return conn.execute(f"SELECT COUNT(*) {body}", params).fetchone()[0]


def options() -> dict[str, list]:
    """Choices for the filter menus, from what's actually in the database."""
    init_db()
    with get_conn() as conn:
        return {
            "agencies": [r[0] for r in conn.execute(
                f"SELECT {DEPT_SQL} AS d, COUNT(*) FROM opportunities o WHERE o.agency IS NOT NULL "
                "GROUP BY d ORDER BY 2 DESC")],
            "set_asides": [tuple(r) for r in conn.execute(
                "SELECT set_aside_code, MIN(set_aside) FROM opportunities WHERE set_aside_code IS NOT NULL "
                "AND set_aside_code <> 'NONE' GROUP BY 1 ORDER BY COUNT(*) DESC")],
            "types": [r[0] for r in conn.execute(
                "SELECT notice_type FROM opportunities WHERE notice_type IS NOT NULL GROUP BY 1 ORDER BY COUNT(*) DESC")],
        }
