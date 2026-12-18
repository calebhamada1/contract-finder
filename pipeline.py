"""Pipeline: postings the company is tracking, with a status and notes.

Every status change is also logged in pipeline_events, so the dashboard can show
when each posting moved and how long things take.
"""

from db import get_conn, init_db

STATUSES = ["Interested", "Pending", "Bidding", "Won", "Lost", "Archived", "Deleted"]
ACTIVE = ["Interested", "Pending", "Bidding"]
CLOSED = ["Won", "Lost"]
HIDDEN = ["Archived", "Deleted"]

STATUS_ICONS = {
    "Interested": "⭐", "Pending": "⏳", "Bidding": "✍️", "Won": "🏆",
    "Lost": "❌", "Archived": "📦", "Deleted": "🗑️",
}

def get_entry(company_id: int, notice_id: str):
    init_db()
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM pipeline WHERE company_id=? AND opportunity_id=?", (company_id, notice_id)
        ).fetchone()


def statuses_for(company_id: int) -> dict[str, str]:
    """{notice_id: status} for everything in the pipeline (used to badge cards)."""
    init_db()
    with get_conn() as conn:
        return {r[0]: r[1] for r in conn.execute(
            "SELECT opportunity_id, status FROM pipeline WHERE company_id=?", (company_id,))}


def set_status(company_id: int, notice_id: str, status: str) -> None:
    """Add the posting to the pipeline, or move it to a new status."""
    if status not in STATUSES:
        raise ValueError(f"Unknown status: {status}")
    init_db()
    with get_conn() as conn:
        old = conn.execute(
            "SELECT status FROM pipeline WHERE company_id=? AND opportunity_id=?", (company_id, notice_id)
        ).fetchone()
        if old and old[0] == status:
            return
        conn.execute(
            """INSERT INTO pipeline (company_id, opportunity_id, status) VALUES (?, ?, ?)
               ON CONFLICT(company_id, opportunity_id)
               DO UPDATE SET status=excluded.status, updated_at=CURRENT_TIMESTAMP""",
            (company_id, notice_id, status),
        )
        conn.execute(
            "INSERT INTO pipeline_events (company_id, opportunity_id, status) VALUES (?, ?, ?)",
            (company_id, notice_id, status),
        )


def set_notes(company_id: int, notice_id: str, notes: str) -> None:
    init_db()
    with get_conn() as conn:
        conn.execute(
            """UPDATE pipeline SET notes=?, updated_at=CURRENT_TIMESTAMP
               WHERE company_id=? AND opportunity_id=?""",
            (notes.strip(), company_id, notice_id),
        )


def set_details(company_id: int, notice_id: str, due_date: str | None, owner: str | None) -> None:
    """Your own due date (YYYY-MM-DD) and the person who owns it."""
    init_db()
    with get_conn() as conn:
        conn.execute(
            """UPDATE pipeline SET due_date=?, owner=?, updated_at=CURRENT_TIMESTAMP
               WHERE company_id=? AND opportunity_id=?""",
            (due_date or None, (owner or "").strip() or None, company_id, notice_id),
        )


def history(company_id: int, notice_id: str) -> list:
    init_db()
    with get_conn() as conn:
        return conn.execute(
            """SELECT status, datetime(at, 'localtime') AS at FROM pipeline_events
               WHERE company_id=? AND opportunity_id=? ORDER BY id""",
            (company_id, notice_id),
        ).fetchall()


def remove(company_id: int, notice_id: str) -> None:
    """Take a posting out of the pipeline entirely (notes and history included)."""
    init_db()
    with get_conn() as conn:
        conn.execute("DELETE FROM pipeline WHERE company_id=? AND opportunity_id=?", (company_id, notice_id))
        conn.execute("DELETE FROM pipeline_events WHERE company_id=? AND opportunity_id=?",
                     (company_id, notice_id))


def entries(company_id: int, statuses: list[str]) -> list:
    """Pipeline entries joined with posting details and fit score."""
    init_db()
    with get_conn() as conn:
        return conn.execute(
            f"""SELECT p.status, p.notes, p.owner, p.due_date, datetime(p.created_at, 'localtime') AS added_at,
                       (SELECT datetime(MAX(e.at), 'localtime') FROM pipeline_events e
                         WHERE e.company_id = p.company_id
                           AND e.opportunity_id = p.opportunity_id) AS moved_at,
                       o.*, m.fit_score, m.reasons
                FROM pipeline p
                JOIN opportunities o ON o.notice_id = p.opportunity_id
                LEFT JOIN matches m ON m.opportunity_id = p.opportunity_id AND m.company_id = p.company_id
                WHERE p.company_id = ? AND p.status IN ({','.join('?' for _ in statuses)})
                ORDER BY COALESCE(o.response_deadline, '9999') ASC""",
            [company_id, *statuses],
        ).fetchall()
