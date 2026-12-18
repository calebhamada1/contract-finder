"""Pull new contract postings from SAM.gov into SQLite.

Usage:
    python sam_pull.py                 # postings from the last 1 day
    python sam_pull.py --days 3        # last 3 days
    python sam_pull.py --descriptions 5   # also fetch full text for up to 5 postings

Needs a SAM.gov public API key in a .env file next to this script:
    SAM_API_KEY=your-key-here

Note: SAM.gov limits how many API calls a key can make per day, so each
page of results (up to 1000 postings) and each description is one call.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from dataclasses import dataclass

import history
from codes import PTYPES
from config import load_env
from db import get_conn, init_db
from scoring import score_all

SEARCH_URL = "https://api.sam.gov/opportunities/v2/search"
PAGE_SIZE = 1000  # SAM.gov maximum

# Notice types worth bidding on. Kept for reference; pulls now use ALL_TYPES.
# o = Solicitation, k = Combined Synopsis/Solicitation, p = Presolicitation,
# r = Sources Sought, s = Special Notice
BID_TYPES = ["o", "k", "p", "r", "s"]
# We also pull award notices (a) and justifications (u). They are labeled, never scored and
# never shown in Matches (you can't bid on them), but they feed award history.
ALL_TYPES = list(PTYPES)

DEFAULT_DAILY_CALL_LIMIT = 8


def load_api_key() -> str:
    load_env()
    key = os.environ.get("SAM_API_KEY")
    if not key:
        raise SamError("No SAM_API_KEY found. Put SAM_API_KEY=... in a .env file (see .env.example).")
    return key


class SamError(Exception):
    """Something went wrong talking to SAM.gov (message is safe to show the user)."""


def daily_call_limit() -> int:
    load_env()
    try:
        return int(os.environ.get("SAM_DAILY_CALL_LIMIT", DEFAULT_DAILY_CALL_LIMIT))
    except ValueError:
        return DEFAULT_DAILY_CALL_LIMIT


def calls_today(service: str = "sam") -> int:
    """How many calls we've made to this service today (local time)."""
    init_db()
    with get_conn() as conn:
        return conn.execute(
            """SELECT COUNT(*) FROM api_calls WHERE service=?
               AND date(at, 'localtime') = date('now', 'localtime')""", (service,)).fetchone()[0]


def _log_call(kind: str) -> None:
    with get_conn() as conn:
        conn.execute("INSERT INTO api_calls (service, kind) VALUES ('sam', ?)", (kind,))


def http_get(url: str, params: dict, timeout: int = 60) -> bytes:
    # The call guard: SAM.gov keys can be capped at about 10 calls a day, so stop
    # before we hit that and leave room for the 7:00 AM job.
    limit = daily_call_limit()
    if calls_today() >= limit:
        raise SamError(f"Today's SAM.gov call limit ({limit}) is used up, so nothing was fetched. "
                       "It resets at midnight. You can raise SAM_DAILY_CALL_LIMIT in .env.")
    _log_call("description" if "noticedesc" in url else "search")
    sep = "&" if "?" in url else "?"  # description URLs already carry ?noticeid=...
    full = f"{url}{sep}{urllib.parse.urlencode(params, doseq=True)}"
    req = urllib.request.Request(full, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:500]
        if e.code == 429:
            raise SamError("SAM.gov says too many requests (daily limit reached). Try again tomorrow.") from e
        raise SamError(f"SAM.gov returned HTTP {e.code}: {body}") from e
    except TimeoutError as e:
        raise SamError("SAM.gov took too long to answer. Try again in a bit.") from e
    except urllib.error.URLError as e:
        raise SamError(f"Couldn't reach SAM.gov: {e.reason}") from e


def fetch_page(api_key: str, posted_from: date, posted_to: date, offset: int) -> dict:
    params = {
        "api_key": api_key,
        "postedFrom": posted_from.strftime("%m/%d/%Y"),
        "postedTo": posted_to.strftime("%m/%d/%Y"),
        "limit": PAGE_SIZE,
        "offset": offset,
        "ptype": ALL_TYPES,
    }
    return json.loads(http_get(SEARCH_URL, params))


def nested(d, *keys):
    """Safely read d[k1][k2]... returning None if anything is missing."""
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def to_row(rec: dict) -> dict:
    pop = rec.get("placeOfPerformance") or {}
    return {
        "notice_id": rec.get("noticeId"),
        "title": rec.get("title"),
        "solicitation_number": rec.get("solicitationNumber"),
        "agency": rec.get("fullParentPathName"),
        "notice_type": rec.get("type"),
        "naics_code": rec.get("naicsCode"),
        # SAM's docs use two different names for these; accept either.
        "set_aside_code": rec.get("typeOfSetAside") or rec.get("setAsideCode"),
        "set_aside": rec.get("typeOfSetAsideDescription") or rec.get("setAside"),
        "pop_city": nested(pop, "city", "name"),
        # Usually state.code, but some postings only fill state.name (e.g. "AL").
        "pop_state": nested(pop, "state", "code") or nested(pop, "state", "name"),
        "pop_zip": pop.get("zip"),
        "pop_country": nested(pop, "country", "code"),
        "posted_date": rec.get("postedDate"),
        "response_deadline": rec.get("responseDeadLine"),
        "active": rec.get("active"),
        "sam_link": f"https://sam.gov/opp/{rec.get('noticeId')}/view",
        "description_url": rec.get("description"),
        "raw_json": json.dumps(rec),
        # Added after v1: links amendments, makes "closed" easy to query, PSC for filters.
        "solicitation_key": history.solicitation_key(rec.get("solicitationNumber"), rec.get("fullParentPathName")),
        "deadline_utc": history.deadline_utc(rec.get("responseDeadLine")),
        "psc_code": rec.get("classificationCode"),
    }


UPSERT_SQL = """
INSERT INTO opportunities (
    notice_id, title, solicitation_number, agency, notice_type, naics_code,
    set_aside_code, set_aside, pop_city, pop_state, pop_zip, pop_country,
    posted_date, response_deadline, active, sam_link, description_url, raw_json,
    solicitation_key, deadline_utc, psc_code
) VALUES (
    :notice_id, :title, :solicitation_number, :agency, :notice_type, :naics_code,
    :set_aside_code, :set_aside, :pop_city, :pop_state, :pop_zip, :pop_country,
    :posted_date, :response_deadline, :active, :sam_link, :description_url, :raw_json,
    :solicitation_key, :deadline_utc, :psc_code
)
ON CONFLICT(notice_id) DO UPDATE SET
    title=excluded.title, solicitation_number=excluded.solicitation_number,
    agency=excluded.agency, notice_type=excluded.notice_type,
    naics_code=excluded.naics_code, set_aside_code=excluded.set_aside_code,
    set_aside=excluded.set_aside, pop_city=excluded.pop_city,
    pop_state=excluded.pop_state, pop_zip=excluded.pop_zip,
    pop_country=excluded.pop_country, posted_date=excluded.posted_date,
    response_deadline=excluded.response_deadline, active=excluded.active,
    sam_link=excluded.sam_link, description_url=excluded.description_url,
    raw_json=excluded.raw_json, solicitation_key=excluded.solicitation_key,
    deadline_utc=excluded.deadline_utc, psc_code=excluded.psc_code,
    updated_at=CASE WHEN opportunities.raw_json IS excluded.raw_json
                    THEN opportunities.updated_at ELSE CURRENT_TIMESTAMP END
"""


@dataclass
class SaveResult:
    new: int = 0       # notice IDs we had never seen (amendments count as new)
    updated: int = 0   # notice IDs we had, whose tracked fields changed


def save_records(conn, records: list[dict]) -> SaveResult:
    """Upsert SAM records into the database, recording amendment history as we go."""
    result = SaveResult()
    keys = set()
    for rec in records:
        if not rec.get("noticeId"):
            continue
        row = to_row(rec)
        kind, old = history.before_save(conn, row)
        conn.execute(UPSERT_SQL, row)
        if history.after_save(conn, row, kind, old):
            result.updated += 1
        if kind != "same":
            result.new += 1
        if row["solicitation_key"]:
            keys.add(row["solicitation_key"])
    history.refresh_latest(conn, keys)  # newest version of each posting shows in lists
    return result


def fetch_descriptions(conn, api_key: str, max_count: int) -> int:
    """Fetch full description text for postings that don't have it yet."""
    rows = conn.execute(
        """SELECT notice_id, description_url FROM opportunities
           WHERE description IS NULL AND description_url LIKE 'http%'
           ORDER BY posted_date DESC LIMIT ?""",
        (max_count,),
    ).fetchall()
    for r in rows:
        conn.commit()  # the call log writes on its own connection
        _fetch_and_save_description(conn, api_key, r["notice_id"], r["description_url"])
        time.sleep(0.5)
    return len(rows)


NO_DESCRIPTION = "(SAM.gov has no description for this posting.)"


def _fetch_and_save_description(conn, api_key: str, notice_id: str, url: str) -> str:
    try:
        # SAM.gov's description service is slow: often about a minute per posting.
        raw = http_get(url, {"api_key": api_key}, timeout=180)
        try:
            text = json.loads(raw).get("description", "")
        except (json.JSONDecodeError, AttributeError):
            text = raw.decode("utf-8", "replace")
    except SamError as e:
        if "HTTP 404" not in str(e):
            raise
        text = ""
    text = text.strip() or NO_DESCRIPTION
    conn.execute("UPDATE opportunities SET description=? WHERE notice_id=?", (text, notice_id))
    return text


def fetch_description(notice_id: str) -> str:
    """Fetch and save one posting's full description (1 API call). Raises SamError on failure."""
    api_key = load_api_key()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT description_url FROM opportunities WHERE notice_id=?", (notice_id,)
        ).fetchone()
        if not row or not (row["description_url"] or "").startswith("http"):
            text = NO_DESCRIPTION
            conn.execute("UPDATE opportunities SET description=? WHERE notice_id=?", (text, notice_id))
            return text
        return _fetch_and_save_description(conn, api_key, notice_id, row["description_url"])


def pull(days: int = 1, descriptions: int = 0, max_pages: int = 5) -> dict:
    """Pull postings from the last `days` days, save and re-score them. Returns counts.

    Raises SamError if SAM.gov can't be reached or refuses.
    """
    api_key = load_api_key()
    init_db()

    posted_to = date.today()
    posted_from = posted_to - timedelta(days=days)
    print(f"Pulling SAM.gov postings from {posted_from} to {posted_to}...")

    calls = fetched = new = updated = 0
    total = None
    offset = 0
    errors: list[str] = []
    with get_conn() as conn:
        seen_this_run = set()
        while calls < max_pages:
            conn.commit()  # save earlier pages first; the call log writes on its own connection
            try:
                data = fetch_page(api_key, posted_from, posted_to, offset)
            except SamError as e:
                # Log the failed pull too, so the site can show what happened, then stop.
                errors.append(str(e))
                conn.execute(
                    """INSERT INTO pull_log (posted_from, posted_to, total_on_sam, fetched, new_records,
                                             api_calls, updated_records, errors)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (str(posted_from), str(posted_to), total, None, new, calls, updated,
                     "; ".join(errors)),
                )
                conn.commit()
                raise
            calls += 1
            total = data.get("totalRecords", 0)
            records = data.get("opportunitiesData") or []
            repeats = sum(1 for r in records if r.get("noticeId") in seen_this_run)
            if calls > 1 and repeats > len(records) // 2:
                print(f"  Warning: page {calls} repeated {repeats} postings from earlier pages; "
                      "SAM's offset may not be a page index. Check the offset logic.")
            seen_this_run.update(r["noticeId"] for r in records if r.get("noticeId"))
            saved = save_records(conn, records)
            new += saved.new
            updated += saved.updated
            fetched += len(records)
            print(f"  page {calls}: {len(records)} postings ({fetched} of {total})")
            if len(records) < PAGE_SIZE or fetched >= total:
                break
            offset += 1  # SAM's offset is a page index
            time.sleep(1)

        if total and fetched < total:
            print(f"  Stopped after {max_pages} pages; {total - fetched} postings not pulled.")

        if descriptions:
            try:
                n = fetch_descriptions(conn, api_key, descriptions)
                calls += n
                print(f"  fetched descriptions for {n} postings")
            except SamError as e:
                errors.append(f"descriptions: {e}")
                print(f"  descriptions skipped: {e}")

        conn.execute(
            """INSERT INTO pull_log (posted_from, posted_to, total_on_sam, fetched, new_records, api_calls,
                                     updated_records, errors)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (str(posted_from), str(posted_to), total, fetched, new, calls, updated,
             "; ".join(errors) or None),
        )

    print(f"Done. {fetched} postings fetched, {new} new, {updated} updated. API calls used: {calls}.")

    scored = score_all()
    if scored:
        print(f"Re-scored {scored} postings against your company profile.")
    return {"posted_from": str(posted_from), "posted_to": str(posted_to), "total": total,
            "fetched": fetched, "new": new, "updated": updated, "api_calls": calls, "errors": errors}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=1, help="how many days back to pull (default 1)")
    ap.add_argument("--descriptions", type=int, default=0,
                    help="also fetch full description text for up to N postings (1 API call each)")
    ap.add_argument("--max-pages", type=int, default=5,
                    help="stop after this many pages of 1000 (protects your daily limit)")
    args = ap.parse_args()
    pull(args.days, args.descriptions, args.max_pages)

    with get_conn() as conn:
        latest = conn.execute(
            """SELECT posted_date, notice_type, naics_code, title FROM opportunities
               ORDER BY posted_date DESC LIMIT 5"""
        ).fetchall()
    if latest:
        print("\nNewest postings in the database:")
        for r in latest:
            print(f"  {r['posted_date'][:10]}  {r['notice_type'] or '':<34} {r['naics_code'] or '------'}  {r['title']}")


if __name__ == "__main__":
    try:
        main()
    except SamError as e:
        sys.exit(str(e))
