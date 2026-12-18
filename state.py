"""Small pieces of app state: last visit (for New/Updated badges), saved searches, usage counts."""

import json
from datetime import datetime, timezone

from db import get_conn, init_db

LAST_VISIT_KEY = "last_visit_at"


def now_sql() -> str:
    """Current UTC time in SQLite's 'YYYY-MM-DD HH:MM:SS' format (same as CURRENT_TIMESTAMP)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def get(key: str, default: str | None = None) -> str | None:
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM app_state WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def put(key: str, value: str) -> None:
    init_db()
    with get_conn() as conn:
        conn.execute("INSERT INTO app_state (key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def start_visit() -> str | None:
    """Call once per browser session. Returns the previous visit time and records this one.

    Postings first seen (or changed) after the previous visit get New / Updated badges.
    """
    previous = get(LAST_VISIT_KEY)
    put(LAST_VISIT_KEY, now_sql())
    return previous


# ---- Usage counter (local only; nothing leaves this computer) -----------------
def count(event: str) -> None:
    init_db()
    with get_conn() as conn:
        conn.execute("""INSERT INTO usage_counts (day, event, count) VALUES (date('now', 'localtime'), ?, 1)
                        ON CONFLICT(day, event) DO UPDATE SET count = count + 1""", (event,))


def usage_summary(days: int = 30) -> list:
    init_db()
    with get_conn() as conn:
        return conn.execute(
            """SELECT event, SUM(count) AS n FROM usage_counts
               WHERE day >= date('now', 'localtime', ?) GROUP BY event ORDER BY n DESC""",
            (f"-{days} days",)).fetchall()


# ---- Saved searches -----------------------------------------------------------
def save_search(company_id: int, name: str, query: str, filters: dict | None = None) -> int:
    init_db()
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO saved_searches (company_id, name, query, filters) VALUES (?, ?, ?, ?)",
                           (company_id, name.strip() or query, query, json.dumps(filters or {})))
        new_id = cur.lastrowid
    count("saved_search_created")  # after the insert is committed (one writer at a time)
    return new_id


def saved_searches(company_id: int) -> list[dict]:
    init_db()
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM saved_searches WHERE company_id=? ORDER BY name", (company_id,)).fetchall()
    return [dict(r) | {"filters": json.loads(r["filters"] or "{}")} for r in rows]


def mark_viewed(search_id: int) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE saved_searches SET last_viewed_at=CURRENT_TIMESTAMP WHERE id=?", (search_id,))


def delete_search(search_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM saved_searches WHERE id=?", (search_id,))


def set_in_digest(search_id: int, on: bool) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE saved_searches SET in_digest=? WHERE id=?", (1 if on else 0, search_id))


def save_feedback(page: str, text: str) -> None:
    """Keep a feedback note on this computer (nothing is sent anywhere)."""
    init_db()
    with get_conn() as conn:
        conn.execute("INSERT INTO app_feedback (page, text) VALUES (?, ?)", (page, text.strip()))


def feedback_notes(limit: int = 50) -> list:
    init_db()
    with get_conn() as conn:
        return conn.execute("SELECT page, text, at FROM app_feedback ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
