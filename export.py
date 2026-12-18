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


# ---- Calendar (.ics) ---------------------------------------------------------------
# One event per response deadline, so deadlines show up in Outlook, Google or Apple Calendar.

def _ics_text(value: str) -> str:
    """Escape text the way the calendar format (RFC 5545) wants it."""
    return (value or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Calendar lines may be at most 75 characters; longer ones continue on the next line after a space."""
    out = []
    while len(line) > 74:
        out.append(line[:74])
        line = " " + line[74:]
    out.append(line)
    return "\r\n".join(out)


def ics(rows: list, now: str | None = None) -> str:
    """A calendar file with a 1-hour event at each posting's response deadline, plus a reminder a day before."""
    from datetime import datetime, timezone
    stamp = now or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Contract Finder//Deadlines//EN", "CALSCALE:GREGORIAN"]
    for r in rows:
        dl = r["deadline_utc"]
        if not dl:
            continue
        start = dl.replace("-", "").replace(":", "").replace(" ", "T") + "Z"
        hour = int(start[9:11])
        end = start[:9] + f"{min(hour + 1, 23):02d}" + start[11:]
        title = r["title"] or "Contract posting"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{r['notice_id']}@contract-finder",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{start}",
            f"DTEND:{end}",
            _fold(f"SUMMARY:{_ics_text('Due: ' + title)}"),
            _fold(f"DESCRIPTION:{_ics_text('Response deadline for ' + title + '. ' + (r['sam_link'] or ''))}"),
            _fold(f"URL:{r['sam_link'] or ''}"),
            "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Contract deadline tomorrow", "TRIGGER:-P1D", "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def posting_ics(notice_id: str) -> str:
    init_db()
    with get_conn() as conn:
        rows = conn.execute("SELECT notice_id, title, deadline_utc, sam_link FROM opportunities WHERE notice_id=?",
                            (notice_id,)).fetchall()
    return ics(rows)


def pipeline_ics(company_id: int) -> str:
    """Deadlines of everything you're still pursuing (Interested, Pending, Bidding)."""
    init_db()
    with get_conn() as conn:
        rows = conn.execute(
            f"""SELECT o.notice_id, o.title, o.deadline_utc, o.sam_link FROM pipeline p
                JOIN opportunities o ON o.notice_id = p.opportunity_id
                WHERE p.company_id = ? AND p.status IN ('Interested', 'Pending', 'Bidding') AND {OPEN_SQL}
                ORDER BY o.deadline_utc""", (company_id,)).fetchall()
    return ics(rows)
