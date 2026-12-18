"""Amendment history: link versions of the same posting and record what changed.

SAM.gov gives every amendment its own notice ID but keeps the solicitation number.
We link versions by "solicitation key" = solicitation number + top-level agency (two
agencies could reuse a number). Lists show only the newest version (is_latest = 1);
the posting page shows what changed, e.g. "deadline moved from Jan 5 to Jan 12".
"""

import json
from datetime import datetime, timezone

from scoring import parse_deadline

# Fields worth telling the user about when they change.
TRACKED = {
    "title": "title",
    "response_deadline": "deadline",
    "set_aside": "set-aside",
    "naics_code": "NAICS code",
    "notice_type": "notice type",
    "active": "active status",
    "pop_state": "place of performance",
    "psc_code": "product/service code",
}

# When two versions were posted the same day, the later stage of the process wins.
TYPE_RANK = {"Special Notice": 0, "Sources Sought": 1, "Presolicitation": 2,
             "Solicitation": 3, "Combined Synopsis/Solicitation": 3,
             "Justification": 4, "Award Notice": 5}


def solicitation_key(solicitation_number: str | None, agency_path: str | None) -> str | None:
    """'W51AA127QA009' + 'DEPT OF DEFENSE.DEPT OF THE ARMY...' -> 'W51AA127QA009|DEPT OF DEFENSE'."""
    num = (solicitation_number or "").strip().upper().replace(" ", "")
    if len(num) < 4:  # blank or junk numbers like "N/A" can't link anything
        return None
    if num in {"NONE", "N/A", "NA", "TBD", "TBA"}:
        return None
    top = (agency_path or "").split(".")[0].strip().upper()
    return f"{num}|{top}"


def deadline_utc(text: str | None) -> str | None:
    """Deadline as UTC 'YYYY-MM-DD HH:MM:SS', the format SQLite's datetime('now') uses."""
    dt = parse_deadline(text)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if dt else None


def _rank_sql() -> str:
    cases = " ".join(f"WHEN '{t}' THEN {r}" for t, r in TYPE_RANK.items())
    return f"CASE o2.notice_type {cases} ELSE 2 END"


def refresh_latest(conn, keys: set[str] | None = None) -> None:
    """Mark the newest version in each linked group as is_latest = 1, the rest 0."""
    where = "solicitation_key IS NOT NULL"
    params: list = []
    if keys is not None:
        if not keys:
            return
        where += f" AND solicitation_key IN ({','.join('?' for _ in keys)})"
        params = list(keys)
    conn.execute(
        f"""UPDATE opportunities SET is_latest = (notice_id = (
                SELECT o2.notice_id FROM opportunities o2
                WHERE o2.solicitation_key = opportunities.solicitation_key
                ORDER BY o2.posted_date DESC, {_rank_sql()} DESC, o2.rowid DESC LIMIT 1))
            WHERE {where}""",
        params,
    )
    conn.execute("UPDATE opportunities SET is_latest = 1 WHERE solicitation_key IS NULL AND is_latest IS NOT 1")


def changes(old: dict, new: dict, skip: tuple = ()) -> list[tuple[str, str | None, str | None]]:
    """(field, old value, new value) for every tracked field that differs."""
    out = []
    for field in TRACKED:
        if field in skip:
            continue
        a, b = old.get(field), new.get(field)
        if (a or None) != (b or None):
            out.append((field, a, b))
    return out


def record(conn, key, notice_id, previous_id, diffs, when: str | None = None) -> None:
    for field, a, b in diffs:
        conn.execute(
            """INSERT INTO notice_history (solicitation_key, notice_id, previous_notice_id, field,
                                           old_value, new_value, changed_at)
               VALUES (?, ?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))""",
            (key, notice_id, previous_id, field, a, b, when),
        )


FIELDS_SQL = ", ".join(["notice_id", "solicitation_key", "posted_date", *TRACKED])


def before_save(conn, row: dict) -> tuple[str, dict | None]:
    """Look up what we already know about this posting before it is saved.

    Returns ("same", old_row) if we've seen this notice ID, ("amendment", latest_row) if it is a
    new version of a linked posting, or ("new", None).
    """
    old = conn.execute(f"SELECT {FIELDS_SQL} FROM opportunities WHERE notice_id=?",
                       (row["notice_id"],)).fetchone()
    if old:
        return "same", dict(old)
    if row.get("solicitation_key"):
        prev = conn.execute(
            f"""SELECT {FIELDS_SQL} FROM opportunities WHERE solicitation_key=?
                ORDER BY is_latest DESC, posted_date DESC, rowid DESC LIMIT 1""",
            (row["solicitation_key"],)).fetchone()
        if prev:
            return "amendment", dict(prev)
    return "new", None


def after_save(conn, row: dict, kind: str, old: dict | None) -> bool:
    """Record changes. Returns True if a known posting changed (counts as 'updated')."""
    if kind == "same":
        diffs = changes(old, row)
        record(conn, row.get("solicitation_key"), row["notice_id"], row["notice_id"], diffs)
        return bool(diffs)
    if kind == "amendment":
        diffs = [("version", old["notice_type"], row.get("notice_type"))] + changes(old, row, skip=("notice_type",))
        record(conn, row["solicitation_key"], row["notice_id"], old["notice_id"], diffs)
    return False


def backfill(conn) -> None:
    """Fill the post-v1 columns for rows saved before they existed, and build history
    for linked postings already in the database. Safe to run more than once."""
    rows = conn.execute(
        """SELECT notice_id, solicitation_number, agency, response_deadline, raw_json FROM opportunities
           WHERE solicitation_key IS NULL OR deadline_utc IS NULL OR psc_code IS NULL"""
    ).fetchall()
    for r in rows:
        try:
            psc = json.loads(r["raw_json"] or "{}").get("classificationCode")
        except json.JSONDecodeError:
            psc = None
        conn.execute(
            """UPDATE opportunities SET solicitation_key = COALESCE(solicitation_key, ?),
                      deadline_utc = COALESCE(deadline_utc, ?), psc_code = COALESCE(psc_code, ?)
               WHERE notice_id = ?""",
            (solicitation_key(r["solicitation_number"], r["agency"]), deadline_utc(r["response_deadline"]),
             psc, r["notice_id"]),
        )
    refresh_latest(conn)

    # Groups with several versions but no history yet: compare each version with the one before.
    groups = conn.execute(
        """SELECT solicitation_key FROM opportunities WHERE solicitation_key IS NOT NULL
           GROUP BY 1 HAVING COUNT(*) > 1
           AND solicitation_key NOT IN (SELECT solicitation_key FROM notice_history
                                        WHERE solicitation_key IS NOT NULL)"""
    ).fetchall()
    for (key,) in groups:
        versions = [dict(v) for v in conn.execute(
            f"""SELECT {FIELDS_SQL} FROM opportunities o2 WHERE solicitation_key=?
                ORDER BY posted_date, {_rank_sql()}, rowid""", (key,))]
        for prev, cur in zip(versions, versions[1:]):
            diffs = [("version", prev["notice_type"], cur["notice_type"])] + changes(prev, cur, skip=("notice_type",))
            record(conn, key, cur["notice_id"], prev["notice_id"], diffs, when=cur["posted_date"])


# ---- Reading history back -----------------------------------------------------
def _short_date(text: str | None) -> str:
    dt = parse_deadline(text)
    return dt.strftime("%b %d").replace(" 0", " ") if dt else (text or "none")


def describe(field: str, old: str | None, new: str | None) -> str:
    """One change in plain words."""
    if field == "version":
        return f"New version posted: {new or 'notice'}" + (f" (was {old})" if old and old != new else "")
    if field == "response_deadline":
        if not old:
            return f"Deadline set to {_short_date(new)}"
        if not new:
            return "Deadline removed"
        return f"Deadline moved from {_short_date(old)} to {_short_date(new)}"
    if field == "title":
        return f'Title changed to "{new}"'
    if field == "active" and (new or "").lower() == "no":
        return "Posting was marked inactive"
    name = TRACKED.get(field, field)
    if not old:
        return f"{name.capitalize()} added: {new}"
    if not new:
        return f"{name.capitalize()} removed (was {old})"
    return f"{name.capitalize()} changed from {old} to {new}"


def for_posting(conn, notice_id: str, key: str | None) -> list[dict]:
    """Every recorded change for this posting's group, newest first."""
    if key:
        rows = conn.execute("SELECT * FROM notice_history WHERE solicitation_key=? ORDER BY changed_at DESC, id DESC",
                            (key,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM notice_history WHERE notice_id=? ORDER BY changed_at DESC, id DESC",
                            (notice_id,)).fetchall()
    return [dict(r) | {"text": describe(r["field"], r["old_value"], r["new_value"])} for r in rows]


def versions(conn, key: str | None) -> list:
    if not key:
        return []
    return conn.execute(
        """SELECT notice_id, notice_type, posted_date, response_deadline, is_latest FROM opportunities
           WHERE solicitation_key=? ORDER BY posted_date DESC, rowid DESC""", (key,)).fetchall()


def headline(changes_list: list[dict]) -> str | None:
    """The most useful single change to show on top: a deadline move beats everything else."""
    if not changes_list:
        return None
    pick = next((c for c in changes_list if c["field"] == "response_deadline"), None) \
        or next((c for c in changes_list if c["field"] != "version"), changes_list[0])
    return pick["text"]


def ago(when: str | None, now: datetime | None = None) -> str:
    """'2026-12-16 ...' -> '2 days ago' (relative time, in plain words)."""
    dt = parse_deadline(when.replace(" ", "T") if when and " " in when else when)
    if not dt:
        return ""
    now = now or datetime.now(timezone.utc)
    secs = (now - dt).total_seconds()
    if secs < 0:
        return "just now"
    if secs < 3600:
        return f"{max(1, int(secs // 60))} min ago"
    if secs < 86400:
        h = int(secs // 3600)
        return f"{h} hour{'s' if h != 1 else ''} ago"
    d = int(secs // 86400)
    if d < 60:
        return "yesterday" if d == 1 else f"{d} days ago"
    return dt.strftime("%b %d, %Y").replace(" 0", " ")
