"""Smarter alerts.

1. Changes to postings you're tracking: when a posting in your pipeline gets a new version (amendment,
   moved deadline, new set-aside...), it shows on the dashboard and in the digest until you mark it seen.
2. Contracts ending soon ("recompetes"): past contracts in your industry codes whose work ends in the
   next 1-12 months. The agency usually buys the same thing again, so this is an early heads-up.
   USAspending can't filter by end date, so we ask for contracts with activity in the last ~13 months
   (still running), sized for a small business, biggest first, and keep the ones ending soon.
"""

import json
import logging
from datetime import date, datetime, timedelta, timezone

import awards
import state
from db import get_conn, init_db
from history import describe
from pipeline import ACTIVE

log = logging.getLogger("contract_finder")

# ---------- 1. changes to tracked postings ----------


def _seen_key(company_id: int) -> str:
    return f"alerts_seen_{company_id}"


def tracked_changes(company_id: int, since: str | None = None, unseen_only: bool = True, limit: int = 30) -> list[dict]:
    """Changes recorded after you started tracking a posting, newest first.

    A posting is tracked while it's in your pipeline as Interested, Pending or Bidding. Amendments get a new
    notice ID, so we match on the solicitation key (solicitation number + agency) as well as the ID.
    """
    init_db()
    seen = int(state.get(_seen_key(company_id), "0") or 0) if unseen_only else 0
    marks = ",".join("?" * len(ACTIVE))
    sql = f"""SELECT h.id, h.field, h.old_value, h.new_value, h.changed_at, h.notice_id AS changed_notice,
                     p.opportunity_id, o.title
              FROM pipeline p
              JOIN opportunities o ON o.notice_id = p.opportunity_id
              JOIN notice_history h ON (o.solicitation_key IS NOT NULL AND h.solicitation_key = o.solicitation_key)
                                    OR h.notice_id = p.opportunity_id
              WHERE p.company_id = ? AND p.status IN ({marks}) AND h.id > ?
                AND date(h.changed_at) >= date(p.created_at)"""
    params: list = [company_id, *ACTIVE, seen]
    if since:
        sql += " AND h.changed_at > ?"
        params.append(since)
    sql += " ORDER BY h.id DESC LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    out, dupes = [], set()
    for r in rows:
        if r["id"] in dupes:   # the OR join can match one change twice
            continue
        dupes.add(r["id"])
        out.append({**dict(r), "text": describe(r["field"], r["old_value"], r["new_value"]),
                    # link to the newest version so you see the change itself
                    "link_id": r["changed_notice"] or r["opportunity_id"]})
    return out


def mark_seen(company_id: int) -> None:
    """Hide the current changes (new ones will still show up)."""
    with get_conn() as conn:
        top = conn.execute("SELECT COALESCE(MAX(id), 0) FROM notice_history").fetchone()[0]
    state.put(_seen_key(company_id), str(top))


# ---------- 2. contracts ending soon ----------

DEFAULT_MIN_SIZE = 150_000
DEFAULT_MAX_SIZE = 25_000_000
SOON_DAYS = (30, 365)          # ending between 1 and 12 months from now
ACTIVE_LOOKBACK_DAYS = 400     # "still running" = some contract action in the last ~13 months
BANDS = 3                      # size bands, 1 USAspending call each (up to 100 contracts per band)
CACHE_DAYS = 7
FIELDS = ["Award ID", "Recipient Name", "Award Amount", "Start Date", "End Date", "Awarding Agency",
          "Awarding Sub Agency", "Description", "NAICS", "generated_internal_id"]


def size_range(profile: dict) -> tuple[int, int]:
    lo = profile.get("min_contract_size") or DEFAULT_MIN_SIZE
    hi = profile.get("max_contract_size") or DEFAULT_MAX_SIZE
    return int(lo), int(max(hi, lo))


def bands(lo: int, hi: int, n: int = BANDS) -> list[tuple[int, int]]:
    """Split the size range into n bands, evenly on a log scale ($150K-$25M -> about 150K-830K, 830K-4.5M, 4.5M-25M).
    Sorting by size inside one big range would return only contracts near the top; bands give a spread."""
    edges = [round(lo * (hi / lo) ** (i / n)) for i in range(n + 1)] if hi > lo else [lo, hi]
    return [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)]


def recompete_body(profile: dict, band: tuple[int, int], today: date) -> dict:
    lo, hi = band
    return {
        "filters": {
            "award_type_codes": awards.CONTRACT_TYPES,
            "naics_codes": {"require": list(profile["naics_codes"])},
            "award_amounts": [{"lower_bound": lo, "upper_bound": hi}],
            "time_period": [{"start_date": (today - timedelta(days=ACTIVE_LOOKBACK_DAYS)).isoformat(),
                             "end_date": today.isoformat()}],
        },
        "fields": FIELDS, "sort": "Award Amount", "order": "desc", "limit": 100, "page": 1,
    }


def _cache_key(profile: dict) -> str:
    lo, hi = size_range(profile)
    return "recompete|" + ",".join(sorted(profile["naics_codes"])) + f"|{lo}-{hi}"


def ending_soon(raw_results: list, today: date) -> list[dict]:
    """Keep contracts ending in the SOON_DAYS window, soonest first, one row per award."""
    lo, hi = (today + timedelta(days=SOON_DAYS[0])).isoformat(), (today + timedelta(days=SOON_DAYS[1])).isoformat()
    seen, out = set(), []
    for r in raw_results:
        end = (r.get("End Date") or "")[:10]
        key = r.get("generated_internal_id") or r.get("Award ID")
        if not end or not (lo <= end <= hi) or key in seen:
            continue
        seen.add(key)
        naics = r.get("NAICS")
        out.append({
            "award_id": r.get("Award ID"),
            "incumbent": (r.get("Recipient Name") or "").title(),
            "amount": r.get("Award Amount") or 0,
            "start": (r.get("Start Date") or "")[:10],
            "end": end,
            "agency": r.get("Awarding Agency") or "",
            "office": r.get("Awarding Sub Agency") or "",
            "description": (r.get("Description") or "").strip(),
            "naics": naics.get("code") if isinstance(naics, dict) else naics,
            "link": awards.AWARD_PAGE.format(r["generated_internal_id"]) if r.get("generated_internal_id") else None,
        })
    return sorted(out, key=lambda x: x["end"])


def cached_recompetes(profile: dict) -> dict | None:
    """Saved list for this profile (any age), or None. Never calls the API."""
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT summary, fetched_at FROM award_cache WHERE cache_key=?",
                           (_cache_key(profile),)).fetchone()
    if not row:
        return None
    try:
        return {**json.loads(row["summary"]), "fetched_at": row["fetched_at"]}
    except json.JSONDecodeError:
        return None


def is_fresh(saved: dict | None, now: datetime | None = None) -> bool:
    if not saved:
        return False
    now = now or datetime.now(timezone.utc)
    fetched = datetime.fromisoformat(saved["fetched_at"]).replace(tzinfo=timezone.utc)
    return now - fetched < timedelta(days=CACHE_DAYS)


def recompetes(profile: dict, force: bool = False, today: date | None = None) -> dict:
    """Contracts ending soon in your NAICS codes. Uses the saved list for a week unless force.

    Raises awards.AwardsError (friendly message) if USAspending can't be reached.
    """
    if not profile or not profile.get("naics_codes"):
        return {"items": [], "fetched_at": None, "checked": 0}
    saved = cached_recompetes(profile)
    if saved and not force and is_fresh(saved):
        return saved
    today = today or date.today()
    results = []
    for band in bands(*size_range(profile)):
        raw = awards.post(recompete_body(profile, band, today), "recompetes")
        results += raw.get("results") or []
    summary = {"items": ending_soon(results, today), "checked": len(results),
               "naics": list(profile["naics_codes"]), "size": list(size_range(profile))}
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        conn.execute("""INSERT OR REPLACE INTO award_cache (cache_key, naics, psc, agency, summary, fetched_at)
                        VALUES (?, ?, NULL, NULL, ?, ?)""",
                     (_cache_key(profile), ",".join(profile["naics_codes"]), json.dumps(summary), stamp))
    return {**summary, "fetched_at": stamp}
