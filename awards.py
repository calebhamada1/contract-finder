"""Past contract awards from USAspending.gov: who won similar work, for how much, and when.

For a posting we look up contracts from the last 3 years with the same industry code
(NAICS; the product/service code when there's no NAICS) at the same top-level agency.
From those we show the top winners, the biggest awards, and a simple competition
signal (crowded, a few repeat winners, one company dominates, or nothing found).

USAspending is free and needs no key. Each lookup is one API call, saved in the
award_cache table for AWARDS_CACHE_DAYS (default 14), and calls are counted in api_calls
with a daily limit (USASPENDING_DAILY_CALL_LIMIT, default 40).
"""

import csv
import json
import logging
import os
import re
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from clean import agency_name
from config import load_env
from db import get_conn, init_db

log = logging.getLogger(__name__)

API = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
AWARD_PAGE = "https://www.usaspending.gov/award/{}"
YEARS = 3
PAGE_SIZE = 100
DEFAULT_DAILY_LIMIT = 40
DEFAULT_CACHE_DAYS = 14
CONTRACT_TYPES = ["A", "B", "C", "D"]   # definitive contracts, purchase orders, delivery orders, BPA calls
FIELDS = ["Award ID", "Recipient Name", "Award Amount", "Start Date", "End Date", "Awarding Agency",
          "Awarding Sub Agency", "Description", "generated_internal_id"]
AGENCY_FILE = Path(__file__).parent / "data" / "toptier_agencies.csv"

SIGNALS = {
    "none": ("No past awards found", "gray",
             "USAspending shows no contracts for this code at this agency in the last 3 years. It may be new "
             "work, or the agency coded past buys differently."),
    "dominated": ("One company dominates", "red",
                  "One winner took most of the money. Expect a strong incumbent."),
    "few": ("A few repeat winners", "orange",
            "Only a handful of companies have won this work. Learn who they are before you bid."),
    "open": ("Spread across many winners", "green",
             "Many different companies have won this work, so newcomers do get in."),
}


class AwardsError(Exception):
    """A lookup couldn't be done (message is safe to show the user)."""


# ---------- settings ----------

def _int_setting(name: str, default: int) -> int:
    load_env()
    try:
        return max(0, int(os.environ.get(name, default)))
    except ValueError:
        return default


def daily_limit() -> int:
    return _int_setting("USASPENDING_DAILY_CALL_LIMIT", DEFAULT_DAILY_LIMIT)


def cache_days() -> int:
    return _int_setting("AWARDS_CACHE_DAYS", DEFAULT_CACHE_DAYS)


def calls_today() -> int:
    with get_conn() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM api_calls WHERE service='usaspending' "
            "AND date(at, 'localtime') = date('now', 'localtime')").fetchone()[0]


# ---------- agency names ----------

def _norm(name: str) -> str:
    name = name.lower().replace("u.s.", "").replace("united states", "")
    name = re.sub(r"\(.*?\)|[^a-z ]", " ", name)
    words = [w for w in name.split() if w not in {"the", "of", "and"}]
    return " ".join(words)


_AGENCIES: dict[str, str] | None = None


def usaspending_agency(sam_agency: str | None) -> str | None:
    """USAspending's name for a SAM top-level agency ('DEPT OF DEFENSE' -> 'Department of Defense')."""
    global _AGENCIES
    if _AGENCIES is None:
        with AGENCY_FILE.open(encoding="utf-8") as f:
            _AGENCIES = {_norm(r["name"]): r["name"] for r in csv.DictReader(f)}
    top = (sam_agency or "").split(".")[0]
    if not top.strip():
        return None
    return _AGENCIES.get(_norm(agency_name(top)))


# ---------- the lookup ----------

def query_for(opp) -> dict | None:
    """What to look up for a posting: code, code type and agency. None if there's nothing to go on."""
    naics = (opp["naics_code"] or "").strip()
    psc = (opp["psc_code"] or "").strip()
    if not naics and not psc:
        return None
    return {"naics": naics or None, "psc": None if naics else psc,
            "agency": usaspending_agency(opp["agency"])}


def cache_key(q: dict) -> str:
    return f"{q['naics'] or ''}|{q['psc'] or ''}|{q['agency'] or ''}"


def request_body(q: dict, today: date | None = None) -> dict:
    today = today or date.today()
    filters = {
        "award_type_codes": CONTRACT_TYPES,
        "time_period": [{"start_date": today.replace(year=today.year - YEARS).isoformat(),
                         "end_date": today.isoformat()}],
    }
    if q["naics"]:
        filters["naics_codes"] = {"require": [q["naics"]]}
    if q["psc"]:
        filters["psc_codes"] = [q["psc"]]
    if q["agency"]:
        filters["agencies"] = [{"type": "awarding", "tier": "toptier", "name": q["agency"]}]
    return {"filters": filters, "fields": FIELDS, "sort": "Award Amount", "order": "desc",
            "limit": PAGE_SIZE, "page": 1}


def _post(url: str, body: dict) -> dict:
    """One POST to USAspending. Tests replace this function."""
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"User-Agent": "contract-finder", "Accept": "application/json",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as resp:
        return json.loads(resp.read())


def _call(q: dict) -> dict:
    return post(request_body(q), "awards")


def post(body: dict, kind: str, url: str = API) -> dict:
    """One guarded USAspending search: checks the daily limit, logs the call, turns errors into AwardsError.
    url is the award search unless given (competitors.py also uses the spending-by-company search)."""
    if calls_today() >= daily_limit():
        raise AwardsError(f"Today's USAspending lookup limit ({daily_limit()}) is used up. Try again tomorrow, "
                          "or raise USASPENDING_DAILY_CALL_LIMIT in .env.")
    with get_conn() as conn:
        conn.execute("INSERT INTO api_calls (service, kind) VALUES ('usaspending', ?)", (kind,))
    q = body.get("filters", {})
    try:
        return _post(url, body)
    except urllib.error.HTTPError as e:
        log.warning("USAspending HTTP %s for %s", e.code, q)
        raise AwardsError(f"USAspending.gov answered with an error ({e.code}). Try again later.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        log.warning("USAspending unreachable: %s", e)
        raise AwardsError("Couldn't reach USAspending.gov. Check your internet connection and try again.") from e
    except json.JSONDecodeError as e:
        raise AwardsError("USAspending.gov sent something unexpected. Try again later.") from e


def summarize(raw: dict) -> dict:
    """Turn a USAspending answer into winners, top awards and a competition signal."""
    awards = []
    for r in raw.get("results") or []:
        amount = r.get("Award Amount") or 0
        if amount <= 0:
            continue
        awards.append({
            "id": r.get("Award ID"), "winner": (r.get("Recipient Name") or "Unknown").strip(),
            "amount": float(amount), "start": r.get("Start Date"), "end": r.get("End Date"),
            "office": r.get("Awarding Sub Agency"), "description": (r.get("Description") or "").strip(),
            "link": AWARD_PAGE.format(r["generated_internal_id"]) if r.get("generated_internal_id") else None,
        })
    winners: dict[str, dict] = {}
    for a in awards:
        w = winners.setdefault(a["winner"], {"name": a["winner"], "total": 0.0, "count": 0, "last": ""})
        w["total"] += a["amount"]
        w["count"] += 1
        w["last"] = max(w["last"], a["start"] or "")
    ranked = sorted(winners.values(), key=lambda w: -w["total"])
    total = sum(a["amount"] for a in awards)
    more = bool((raw.get("page_metadata") or {}).get("hasNext"))

    if not awards:
        signal = "none"
    elif len(ranked) == 1 or ranked[0]["total"] / total > 0.5:
        signal = "dominated"
    elif len(ranked) < 8 and not more:
        signal = "few"
    else:
        signal = "open"
    return {"count": len(awards), "more": more, "total": total, "winner_count": len(ranked),
            "winners": ranked[:10], "top_awards": awards[:10], "signal": signal,
            "top_share": round(ranked[0]["total"] / total, 3) if awards else 0}


def cached(opp) -> dict | None:
    """Saved lookup for this posting (if fresh enough), else None. Never calls the API."""
    q = query_for(opp)
    if not q:
        return None
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM award_cache WHERE cache_key=?", (cache_key(q),)).fetchone()
    if not row:
        return None
    fetched = datetime.fromisoformat(row["fetched_at"]).replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - fetched > timedelta(days=cache_days()):
        return None
    return {**json.loads(row["summary"]), "query": q, "fetched_at": row["fetched_at"]}


def lookup(opp, force: bool = False) -> dict | None:
    """Award history for a posting: from the cache, or one USAspending call. None if no code to look up."""
    init_db()
    q = query_for(opp)
    if not q:
        return None
    if not force:
        hit = cached(opp)
        if hit:
            return hit
    summary = summarize(_call(q))
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO award_cache (cache_key, naics, psc, agency, summary, fetched_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(cache_key) DO UPDATE SET summary=excluded.summary, fetched_at=excluded.fetched_at""",
            (cache_key(q), q["naics"], q["psc"], q["agency"], json.dumps(summary), now))
    return {**summary, "query": q, "fetched_at": now}


def prefetch(rows, limit: int) -> dict:
    """Look up award history for postings without a fresh cache entry, at most `limit` calls."""
    done, skipped, errors, seen = 0, 0, [], set()
    for opp in rows:
        if done >= limit:
            break
        q = query_for(opp)
        if not q or cache_key(q) in seen:
            continue
        seen.add(cache_key(q))
        if cached(opp):
            skipped += 1
            continue
        try:
            lookup(opp)
            done += 1
        except AwardsError as e:
            errors.append(str(e))
            break
    return {"looked_up": done, "already_saved": skipped, "errors": errors}
