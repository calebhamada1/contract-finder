"""CSV exports of matches and the pipeline, for spreadsheets."""

import csv
import io

from db import get_conn, init_db
from queries import BIDDABLE_SQL, LATEST_SQL, OPEN_SQL


def _csv(rows: list, columns: list[str]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(columns)
    for r in rows:
        w.writerow([r[c] for c in columns])
    return buf.getvalue()


def matches_csv(company_id: int, min_score: int = 50) -> str:
    init_db()
    with get_conn() as conn:
        rows = conn.execute(
            f"""SELECT m.fit_score, o.title, o.agency, o.notice_type, o.naics_code, o.psc_code, o.set_aside,
                       o.pop_state, o.posted_date, o.response_deadline, o.sam_link
                FROM matches m JOIN opportunities o ON o.notice_id = m.opportunity_id
                WHERE m.company_id = ? AND m.fit_score >= ? AND {LATEST_SQL} AND {OPEN_SQL} AND {BIDDABLE_SQL}
                ORDER BY m.fit_score DESC""", (company_id, min_score)).fetchall()
    return _csv(rows, ["fit_score", "title", "agency", "notice_type", "naics_code", "psc_code", "set_aside",
                       "pop_state", "posted_date", "response_deadline", "sam_link"])


def pipeline_csv(company_id: int) -> str:
    init_db()
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT p.status, p.owner, p.due_date, p.notes, m.fit_score, o.title, o.agency,
                      o.response_deadline, o.sam_link
               FROM pipeline p JOIN opportunities o ON o.notice_id = p.opportunity_id
               LEFT JOIN matches m ON m.opportunity_id = p.opportunity_id AND m.company_id = p.company_id
               WHERE p.company_id = ? ORDER BY p.status, o.response_deadline""", (company_id,)).fetchall()
    return _csv(rows, ["status", "owner", "due_date", "notes", "fit_score", "title", "agency",
                       "response_deadline", "sam_link"])
