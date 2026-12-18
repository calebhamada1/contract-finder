"""SQL pieces shared by the list pages, so every page agrees on what "open" and "latest" mean.

All of them assume the opportunities table is aliased as `o`.
"""

# Closed = SAM marked it inactive, or the response deadline has passed.
# deadline_utc is stored in the same format as SQLite's datetime('now'), so they compare as text.
OPEN_SQL = "(COALESCE(o.active, 'Yes') <> 'No' AND (o.deadline_utc IS NULL OR o.deadline_utc >= datetime('now')))"
CLOSED_SQL = f"(NOT {OPEN_SQL})"

# Only the newest version of an amended posting shows in lists.
LATEST_SQL = "COALESCE(o.is_latest, 1) = 1"

# Award notices and justifications can't be bid on.
BIDDABLE_SQL = "COALESCE(o.notice_type, '') NOT IN ('Award Notice', 'Justification', 'Sale of Surplus Property')"


def list_filters(show_closed: bool = False, biddable_only: bool = False) -> str:
    """' AND ...' clauses every list page adds to its WHERE."""
    parts = [LATEST_SQL]
    if not show_closed:
        parts.append(OPEN_SQL)
    if biddable_only:
        parts.append(BIDDABLE_SQL)
    return "".join(f" AND {p}" for p in parts)
