"""Who you're up against: the likely incumbent on a posting, the companies that win your kind of work,
and a profile of any one company.

Everything comes free from USAspending.gov (no key). Every call goes through awards.post, so it counts
toward the daily USAspending limit and is logged in api_calls. Answers are saved in award_cache for a week.

  * for_posting(opp): contracts like this one (same industry code, same agency, matching title words,
    activity in the last 2 years). From those: the likely incumbent, who wins this work, and what
    contracts like it are worth. Also scans the posting text (no API) for sentences naming the
    incumbent or the current contract number; a contract number found there is looked up exactly.
  * market(profile): the companies with the most contract dollars in your NAICS codes (last 3 years).
  * company(name, profile): what one company has won: totals, agencies, contracts ending soon.
"""

import json
import re
import statistics
from datetime import date, datetime, timedelta, timezone

import awards
from clean import agency_name
from db import get_conn, init_db

CACHE_DAYS = 7
SIMILAR_YEARS = 2            # "still running or recently ended": any contract activity in this window
MARKET_YEARS = 3
MAX_KEYWORDS = 4
IDV_TYPES = ["IDV_A", "IDV_B", "IDV_B_A", "IDV_B_B", "IDV_B_C", "IDV_C", "IDV_D", "IDV_E"]
GOODS_NAICS = ("31", "32", "33", "42")   # manufacturing and wholesale: where the work is done matters less
CATEGORY_API = "https://api.usaspending.gov/api/v2/search/spending_by_category/recipient/"
RECIPIENT_PAGE = "https://www.usaspending.gov/recipient/{}/latest"
FIELDS = ["Award ID", "Recipient Name", "Award Amount", "Start Date", "End Date", "Awarding Agency",
          "Awarding Sub Agency", "Description", "NAICS", "generated_internal_id", "recipient_id",
          "Recipient UEI", "Place of Performance State Code"]

# Words that say nothing about *what* is bought. Left out of the title keywords.
STOP_WORDS = set("""
a an and the of for to in on at by with from or as is are be this that these those into per via
service services support supports supporting contract contracts contractor requirement requirements
acquisition procurement notice sources sought solicitation request information rfi rfp rfq rfqs
federal department dept agency office offices provide provides providing various other base year
years option options purchase order orders award awards new follow follow-on recompete combined
synopsis presolicitation pre-solicitation intent sole source brand name equal amendment
government national center centers program programs project projects management general
annual multiple single idiq bpa task delivery period performance location locations site sites
""".split())

PIID = re.compile(r"\b(?=[A-Z0-9-]*\d)(?=[A-Z0-9-]*[A-Z])[A-Z0-9]{2,8}(?:-?[A-Z0-9]{1,8}){1,4}\b")
MENTION = re.compile(r"incumbent|current(?:ly)? (?:contract|contractor|vendor|provider)|existing contract|"
                     r"previous contract|predecessor contract|prior contract|follow[- ]on (?:to|contract)|"
                     r"currently (?:performed|provided) by|currently held by", re.I)


class CompetitorError(awards.AwardsError):
    """A lookup couldn't be done (message is safe to show the user)."""


# ---------- small helpers ----------

def _now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _cache_get(key: str, days: int = CACHE_DAYS) -> dict | None:
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT summary, fetched_at FROM award_cache WHERE cache_key=?", (key,)).fetchone()
    if not row:
        return None
    fetched = datetime.fromisoformat(row["fetched_at"]).replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - fetched > timedelta(days=days):
        return None
    try:
        return {**json.loads(row["summary"]), "fetched_at": row["fetched_at"]}
    except json.JSONDecodeError:
        return None


def _cache_put(key: str, summary: dict, naics: str | None = None, agency: str | None = None) -> dict:
    stamp = _now_stamp()
    with get_conn() as conn:
        conn.execute("""INSERT INTO award_cache (cache_key, naics, psc, agency, summary, fetched_at)
                        VALUES (?, ?, NULL, ?, ?, ?)
                        ON CONFLICT(cache_key) DO UPDATE SET summary=excluded.summary,
                                                             fetched_at=excluded.fetched_at""",
                     (key, naics, agency, json.dumps(summary), stamp))
    return {**summary, "fetched_at": stamp}


def words(text: str) -> list[str]:
    """Meaningful lowercase words, in order, no repeats."""
    out = []
    for w in re.findall(r"[a-z][a-z0-9-]+", (text or "").lower()):
        w = w.strip("-")
        if len(w) >= 4 and w not in STOP_WORDS and not w.isdigit() and w not in out:
            out.append(w)
    return out


def keywords(title: str) -> list[str]:
    """Up to MAX_KEYWORDS words from the title to search award descriptions with (longest first:
    longer words are usually more specific, 'janitorial' over 'clean')."""
    return sorted(words(title), key=len, reverse=True)[:MAX_KEYWORDS]


def company_key(name: str) -> str:
    """'Acme Corp., Inc.' and 'ACME CORP' -> 'acme corp' so the same company groups together."""
    n = re.sub(r"[^a-z0-9& ]", " ", (name or "").lower())
    n = re.sub(r"\b(inc|incorporated|llc|l l c|ltd|co|corp|corporation|company|lp|llp|pllc|the)\b", " ", n)
    return " ".join(n.split())


def _award(r: dict) -> dict:
    naics = r.get("NAICS")
    return {
        "id": r.get("Award ID"),
        "winner": (r.get("Recipient Name") or "Unknown").strip(),
        "recipient_id": r.get("recipient_id"),
        "uei": r.get("Recipient UEI"),
        "amount": float(r.get("Award Amount") or 0),
        "start": (r.get("Start Date") or "")[:10],
        "end": (r.get("End Date") or "")[:10],
        "agency": r.get("Awarding Agency") or "",
        "office": r.get("Awarding Sub Agency") or "",
        "description": (r.get("Description") or "").strip(),
        "naics": naics.get("code") if isinstance(naics, dict) else naics,
        "state": r.get("Place of Performance State Code"),
        "link": awards.AWARD_PAGE.format(r["generated_internal_id"]) if r.get("generated_internal_id") else None,
    }


def size_stats(amounts: list[float]) -> dict | None:
    """Median and middle half of award sizes. None with fewer than 3 awards (too few to mean anything)."""
    amounts = sorted(a for a in amounts if a > 0)
    if len(amounts) < 3:
        return None
    q = statistics.quantiles(amounts, n=4, method="inclusive")
    return {"median": statistics.median(amounts), "low": q[0], "high": q[2],
            "min": amounts[0], "max": amounts[-1], "n": len(amounts)}


def winners(award_list: list[dict], top: int = 10) -> list[dict]:
    """Group awards by company: total won, number of awards, latest start. Biggest first."""
    by: dict[str, dict] = {}
    for a in award_list:
        w = by.setdefault(company_key(a["winner"]) or a["winner"],
                          {"name": a["winner"], "recipient_id": a.get("recipient_id"), "total": 0.0,
                           "count": 0, "last": ""})
        w["total"] += a["amount"]
        w["count"] += 1
        w["last"] = max(w["last"], a["start"] or "")
    return sorted(by.values(), key=lambda w: -w["total"])[:top]


# ---------- 1. incumbent named in the posting text (no API) ----------

def _sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text or "")
    return [s.strip() for s in re.split(r"(?<=[.;:!?])\s+(?=[A-Z(])", text) if s.strip()]


def contract_numbers(sentence: str, exclude: set[str] = frozenset()) -> list[str]:
    """Contract numbers (PIIDs) in a sentence, without hyphens: 'W912DY-20-C-0001' -> 'W912DY20C0001'.
    Needs 10-20 characters with letters and digits, so NAICS codes, dates and phone numbers don't count."""
    out = []
    for m in PIID.findall(sentence.upper()):
        piid = m.replace("-", "")
        digits = sum(c.isdigit() for c in piid)
        if 10 <= len(piid) <= 20 and digits >= 4 and piid not in exclude and piid not in out:
            out.append(piid)
    return out


def text_mentions(texts: dict, solicitation_number: str | None = None, limit: int = 4) -> list[dict]:
    """Sentences in the posting or its attachments that name an incumbent or a current contract.

    texts: source name -> text (as qa.sources gives them). Returns [{"source", "quote", "contract_ids"}].
    """
    exclude = {re.sub(r"[^A-Z0-9]", "", (solicitation_number or "").upper())} - {""}
    out, seen = [], set()
    for source, text in texts.items():
        for s in _sentences(text):
            if len(s) > 600 or not MENTION.search(s):
                continue
            key = s.lower()[:120]
            if key in seen:
                continue
            seen.add(key)
            out.append({"source": source, "quote": s, "contract_ids": contract_numbers(s, exclude)})
            if len(out) >= limit:
                return out
    return out


def _posting_texts(opp) -> dict:
    import qa  # imported here: qa pulls in the Anthropic client, which this module otherwise doesn't need
    return qa.sources(opp).texts


def lookup_contracts(ids: list[str]) -> list[dict]:
    """Exact lookup of contract numbers found in the posting. Biggest first.

    USAspending keeps contracts and umbrella contracts (IDVs: GSA schedules, IDIQs) in separate groups
    that can't be searched together, so if no contract matches we try the IDVs (a second call)."""
    if not ids:
        return []
    for types in (awards.CONTRACT_TYPES, IDV_TYPES):
        raw = awards.post({"filters": {"award_type_codes": types, "award_ids": ids[:10]},
                           "fields": FIELDS, "sort": "Award Amount", "order": "desc", "limit": 20, "page": 1},
                          "incumbent")
        found = [_award(r) for r in raw.get("results") or []]
        if found:
            return found
    return []


# ---------- 2. contracts like this posting ----------

def similar_query(opp) -> dict | None:
    """What to search for: the posting's code and agency, title words, and its state for on-site work
    (janitorial in Virginia competes with Virginia companies; machined parts ship from anywhere)."""
    q = awards.query_for(opp)
    if not q:
        return None
    goods = (q["naics"] or "").startswith(GOODS_NAICS) or (q["psc"] or "")[:1].isdigit()
    state = (opp["pop_state"] or "").strip().upper()
    return {**q, "keywords": keywords(opp["title"] or ""),
            "state": state if (len(state) == 2 and not goods) else None}


def similar_body(q: dict, today: date | None = None) -> dict:
    today = today or date.today()
    filters = {
        "award_type_codes": awards.CONTRACT_TYPES,
        "time_period": [{"start_date": today.replace(year=today.year - SIMILAR_YEARS).isoformat(),
                         "end_date": today.isoformat()}],
    }
    if q["naics"]:
        filters["naics_codes"] = {"require": [q["naics"]]}
    if q["psc"]:
        filters["psc_codes"] = [q["psc"]]
    if q["agency"]:
        filters["agencies"] = [{"type": "awarding", "tier": "toptier", "name": q["agency"]}]
    if q["keywords"]:
        filters["keywords"] = q["keywords"]   # USAspending matches ANY of these words
    if q.get("state"):
        filters["place_of_performance_locations"] = [{"country": "USA", "state": q["state"]}]
    return {"filters": filters, "fields": FIELDS, "sort": "Award Amount", "order": "desc", "limit": 100, "page": 1}


def _posting_key(q: dict) -> str:
    return "competition|" + awards.cache_key(q) + "|" + ",".join(q["keywords"]) + "|" + (q.get("state") or "")


GENERIC_OFFICE_WORDS = {"department", "dept", "administration", "agency", "command", "office", "service",
                        "services", "center", "national", "federal", "acquisition", "contracting", "division"}


def office_words(name: str) -> set[str]:
    """The telling words of an office name: 'Department of the Army' -> {'army'}."""
    return {w for w in awards._norm(agency_name(name)).split() if len(w) > 2 and w not in GENERIC_OFFICE_WORDS}


def _office_words(opp) -> set[str]:
    """Words from the agency path below the department ('DEPT OF THE ARMY', 'VETERANS HEALTH ADMIN'),
    minus the department's own words (every VA office says 'veterans')."""
    parts = (opp["agency"] or "").split(".")
    top = office_words(parts[0]) if parts else set()
    return {w for p in parts[1:] for w in office_words(p)} - top


def incumbent_score(award: dict, opp, kw: list[str], today: date) -> tuple[int, list[str]]:
    """How likely this past contract is the one being bought again (0-100), with the reasons."""
    score, why = 0, []
    desc = set(words(award["description"]))
    title_words = set(words(opp["title"] or ""))
    if title_words:
        overlap = len(desc & title_words) / len(title_words)
        if overlap:
            score += round(50 * min(1.0, overlap * 1.5))
            why.append(f"description shares {len(desc & title_words)} of the posting's title words")
    office = _office_words(opp)
    award_office = office_words(award["office"]) - office_words(award["agency"])
    if office and award_office and len(office & award_office) >= min(2, len(award_office)):
        score += 20
        why.append("same part of the agency")
    if award["end"]:
        end = date.fromisoformat(award["end"])
        if today - timedelta(days=180) <= end <= today + timedelta(days=730):
            score += 20
            why.append(f"ends {end:%b %Y}" if end >= today else f"ended {end:%b %Y}")
    if award.get("state") and opp["pop_state"]:
        if award["state"] == opp["pop_state"]:
            score += 10
            why.append(f"same state ({award['state']})")
        else:
            score -= 25   # different place: probably a different contract for the same kind of work
    score = max(score, 0)
    return min(score, 100), why


def summarize_similar(raw_results: list, opp, today: date | None = None) -> dict:
    today = today or date.today()
    kw = keywords(opp["title"] or "")
    found = [a for a in (_award(r) for r in raw_results) if a["amount"] > 0]
    ranked = []
    for a in found:
        score, why = incumbent_score(a, opp, kw, today)
        if score >= 40:
            ranked.append({**a, "match": score, "why": why})
    ranked.sort(key=lambda a: (-a["match"], -a["amount"]))
    ws = winners(found)
    total = sum(a["amount"] for a in found)
    return {
        "count": len(found), "more": len(raw_results) >= 100, "total": total,
        "winners": ws, "winner_count": len(winners(found, top=10_000)),
        "top_share": round(ws[0]["total"] / total, 3) if found else 0,
        "candidates": ranked[:3], "size": size_stats([a["amount"] for a in found]),
        "keywords": kw,
    }


def cached_for_posting(opp) -> dict | None:
    q = similar_query(opp)
    return _cache_get(_posting_key(q)) if q else None


def for_posting(opp, force: bool = False, texts: dict | None = None) -> dict | None:
    """Competition for one posting: from the cache, or 1-2 USAspending calls. None if there's no code."""
    q = similar_query(opp)
    if not q:
        return None
    if not force:
        hit = _cache_get(_posting_key(q))
        if hit:
            return hit
    raw = awards.post(similar_body(q), "competition")
    results = raw.get("results") or []
    if q.get("state") and len(results) < 3:
        # Too few in the state: widen to the whole country (one more call), still the same agency.
        q = {**q, "state": None}
        results = awards.post(similar_body(q), "competition").get("results") or []
    summary = summarize_similar(results, opp)
    mentions = text_mentions(texts if texts is not None else _posting_texts(opp), opp["solicitation_number"])
    ids = [i for m in mentions for i in m["contract_ids"]]
    summary["mentions"] = mentions
    summary["named"] = lookup_contracts(ids) if ids else []
    summary["query"] = q
    first_key = _posting_key(similar_query(opp))
    saved = _cache_put(first_key, summary, q["naics"], q["agency"])
    return saved


def likely_incumbent(summary: dict) -> dict | None:
    """The best guess at who holds the work now, with how sure we are.

    'Named in the posting' when a contract number in the text matched a real contract; 'Likely' or
    'Possible' when a similar past contract lines up on title words, office, end date and state.
    """
    if summary.get("named"):
        a = summary["named"][0]
        return {**a, "confidence": "Named in the posting",
                "why": ["the posting gives this contract number"]}
    if summary.get("candidates"):
        a = summary["candidates"][0]
        return {**a, "confidence": "Likely" if a["match"] >= 70 else "Possible"}
    return None


# ---------- 3. the market: who wins in your codes ----------

def market_body(naics: list[str], small_only: bool, today: date | None = None) -> dict:
    today = today or date.today()
    filters = {
        "award_type_codes": awards.CONTRACT_TYPES,
        "naics_codes": {"require": list(naics)},
        "time_period": [{"start_date": today.replace(year=today.year - MARKET_YEARS).isoformat(),
                         "end_date": today.isoformat()}],
    }
    if small_only:
        filters["recipient_type_names"] = ["small_business"]
    return {"filters": filters, "limit": 15, "page": 1}


def _market_key(naics: list[str], small_only: bool) -> str:
    return f"market|{','.join(sorted(naics))}|{'small' if small_only else 'all'}"


def cached_market(profile: dict, small_only: bool = True) -> dict | None:
    if not profile or not profile.get("naics_codes"):
        return None
    return _cache_get(_market_key(profile["naics_codes"], small_only))


def market(profile: dict, small_only: bool = True, force: bool = False) -> dict | None:
    """Top companies by contract dollars in your NAICS codes over the last 3 years (one call, saved a week)."""
    if not profile or not profile.get("naics_codes"):
        return None
    key = _market_key(profile["naics_codes"], small_only)
    if not force:
        hit = _cache_get(key)
        if hit:
            return hit
    raw = awards.post(market_body(profile["naics_codes"], small_only), "market", url=CATEGORY_API)
    rows = [{"name": (r.get("name") or "Unknown").strip(), "amount": float(r.get("amount") or 0),
             "recipient_id": r.get("recipient_id"), "uei": r.get("uei"),
             "link": RECIPIENT_PAGE.format(r["recipient_id"]) if r.get("recipient_id") else None}
            for r in raw.get("results") or [] if (r.get("amount") or 0) > 0]
    summary = {"companies": rows, "small_only": small_only, "naics": list(profile["naics_codes"]),
               "years": MARKET_YEARS}
    return _cache_put(key, summary, ",".join(profile["naics_codes"]))


# ---------- 4. one company ----------

def company_body(name: str, today: date | None = None) -> dict:
    today = today or date.today()
    return {"filters": {"award_type_codes": awards.CONTRACT_TYPES,
                        "recipient_search_text": [name],
                        "time_period": [{"start_date": today.replace(year=today.year - MARKET_YEARS).isoformat(),
                                         "end_date": today.isoformat()}]},
            "fields": FIELDS, "sort": "Award Amount", "order": "desc", "limit": 100, "page": 1}


def _company_cache_key(name: str, naics_codes: list[str]) -> str:
    # The NAICS codes are in the key because "won in your codes" depends on them.
    return "company|" + company_key(name) + "|" + ",".join(sorted(naics_codes or []))


def summarize_company(raw_results: list, name: str, naics_codes: list[str], today: date | None = None) -> dict:
    """What one company won: totals, the part in your codes, top agencies, contracts ending soon."""
    today = today or date.today()
    found = [a for a in (_award(r) for r in raw_results) if a["amount"] > 0]
    # The name search is fuzzy ('ACME' also finds 'ACME BUILDERS'); keep exact-name matches when there are any.
    exact = [a for a in found if company_key(a["winner"]) == company_key(name)]
    found = exact or found
    codes = tuple(naics_codes or ())
    yours = [a for a in found if a["naics"] and codes and str(a["naics"]).startswith(codes)]
    agencies: dict[str, dict] = {}
    for a in found:
        g = agencies.setdefault(a["agency"] or "Unknown", {"agency": a["agency"] or "Unknown", "total": 0.0, "count": 0})
        g["total"] += a["amount"]
        g["count"] += 1
    soon_end = (today + timedelta(days=365)).isoformat()
    ending = sorted((a for a in found if a["end"] and today.isoformat() <= a["end"] <= soon_end),
                    key=lambda a: a["end"])
    names = sorted({a["winner"] for a in found})
    first = found[0] if found else {}
    return {
        "name": first.get("winner") or name, "other_names": [n for n in names if n != first.get("winner")][:5],
        "uei": first.get("uei"), "recipient_id": first.get("recipient_id"),
        "link": RECIPIENT_PAGE.format(first["recipient_id"]) if first.get("recipient_id") else None,
        "count": len(found), "more": len(raw_results) >= 100, "total": sum(a["amount"] for a in found),
        "in_your_codes": {"count": len(yours), "total": sum(a["amount"] for a in yours)},
        "agencies": sorted(agencies.values(), key=lambda g: -g["total"])[:8],
        "size": size_stats([a["amount"] for a in found]),
        "ending_soon": ending[:10], "top_awards": found[:12],
    }


def cached_company(name: str, profile: dict | None = None) -> dict | None:
    if not company_key(name):
        return None
    return _cache_get(_company_cache_key(name, (profile or {}).get("naics_codes") or []))


def company(name: str, profile: dict | None = None, force: bool = False) -> dict:
    """Profile of one company from its contracts in the last 3 years (one call, saved a week)."""
    name = re.sub(r"\s+", " ", name or "").strip()
    if len(company_key(name)) < 3:
        raise CompetitorError("Type at least 3 letters of the company's name.")
    codes = (profile or {}).get("naics_codes") or []
    key = _company_cache_key(name, codes)
    if not force:
        hit = _cache_get(key)
        if hit:
            return hit
    raw = awards.post(company_body(name), "company")
    summary = summarize_company(raw.get("results") or [], name, codes)
    summary["searched"] = name
    return _cache_put(key, summary)
