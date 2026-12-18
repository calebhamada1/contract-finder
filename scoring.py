"""Score every posting against the company profile (0-100) and explain why.

The score is the sum of six visible parts:
    Industry (NAICS)            up to 30
    Product/service code (PSC)  up to 15
    Keywords and processes      up to 25
    Set-aside                   up to 15
    Location                    up to 10
    Time left to respond        up to  5
Then small adjustments, each shown with its reason:
    Defense-manufacturer boost  up to +10 (only for companies that make things)
    Requirements check          clearance -10, missing quality certs -5 each (max -10), size -5
    Your feedback               -10 to +10 ("You passed on similar postings")
And the caps from v1 still apply:
    deadline passed -> 0, a set-aside you don't qualify for -> 15 (plus a "Not eligible" badge),
    no industry, product or keyword fit -> 20, sole-source wording -> 25.
Award notices and justifications are never scored (you can't bid on them).

Run on its own with:  python scoring.py
"""

import json
import re
from datetime import datetime, timezone

from codes import is_biddable, naics_label, psc_label
from company import CODE_TO_CERT, is_maker, load_profile, set_aside_codes
from db import get_conn, init_db

NOT_ELIGIBLE_CAP = 15
SOLE_SOURCE_CAP = 25

# Wording that marks a sole-source notice. The (?<!not ...) parts skip phrases
# like "this is not a sole source", which some open solicitations include.
SOLE_SOURCE_PATTERNS = re.compile(
    r"(?<!not )(?<!not a )\bsole[\s-]*source"
    r"|(?<!not )(?<!not a )\bsingle[\s-]*source"
    r"|\bintent to (award|sole|negotiate)"
    r"|\bonly one responsible source"
    r"|\bbrand[\s-]*name justification",
    re.IGNORECASE,
)


def looks_sole_source(title: str | None, description: str | None) -> bool:
    return bool(SOLE_SOURCE_PATTERNS.search(title or "")
                or SOLE_SOURCE_PATTERNS.search(description or ""))


def parse_deadline(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def days_until(deadline: datetime, now: datetime) -> int:
    """Whole days left, counting partial days as a day (so 'due in 5 hours' is 0 = today)."""
    return int((deadline - now).total_seconds() // 86400)


def naics_points(posting_code: str | None, profile_codes: list[str]) -> tuple[int, str | None]:
    if not posting_code:
        return 10, None  # unknown industry: small neutral credit
    best, why = 0, None
    for code in profile_codes:
        if posting_code.startswith(code):
            # Exact 6-digit match is best; a broader prefix is a bit weaker.
            pts = {6: 40, 5: 36, 4: 32, 3: 24, 2: 14}[len(code)]
            if pts > best:
                best = pts
                why = (f"NAICS {posting_code} is one of your codes" if len(code) == 6
                       else f"NAICS {posting_code} falls under your code {code}")
        elif len(code) >= 4 and code[:4] == posting_code[:4]:
            if 20 > best:
                best, why = 20, f"NAICS {posting_code} is in a related industry ({code[:4]}xx)"
    return best, why


def keyword_points(title: str, description: str, keywords: list[str]) -> tuple[int, list[str]]:
    pts, hits = 0, []
    for kw in keywords:
        pattern = re.compile(r"\b" + re.escape(kw) + r"(s|es)?\b", re.IGNORECASE)
        if pattern.search(title or ""):
            pts += 15
            hits.append(f'"{kw}" in the title')
        elif pattern.search(description or ""):
            pts += 8
            hits.append(f'"{kw}" in the description')
    return min(pts, 30), hits


# ---- Version 2: explainable parts -------------------------------------------
WEIGHTS = {"naics": 30, "psc": 15, "keywords": 25, "set_aside": 15, "location": 10, "time": 5}
PART_NAMES = {"naics": "Industry (NAICS)", "psc": "Product/service code", "keywords": "Keywords and processes",
              "set_aside": "Set-aside", "location": "Location", "time": "Time left"}
MAKER_BOOST_MAX = 10
NO_FIT_CAP = 20

# Short certification names for "8(a) only, and you're not 8(a)" messages.
SHORT_CERT = {"Small Business": "small business", "8(a)": "8(a)", "HUBZone": "HUBZone",
              "Service-Disabled Veteran-Owned (SDVOSB)": "SDVOSB", "Veteran-Owned (VA set-asides)": "veteran-owned",
              "Women-Owned (WOSB)": "WOSB", "Economically Disadvantaged Women-Owned (EDWOSB)": "EDWOSB",
              "Indian Economic Enterprise (IEE / ISBEE)": "IEE/ISBEE"}

NSN_PATTERN = re.compile(r"\b\d{4}-?\d{2}-?\d{3}-?\d{4}\b")  # National Stock Number, with or without dashes
DRAWING_PATTERN = re.compile(r"\bdrawings?\b|\btechnical data package\b|\bTDP\b|\bblueprints?\b", re.I)
QTY_PATTERN = re.compile(r"\b(?:qty|quantity)\s*(?:of|:)?\s*(\d{1,5})\b", re.I)
CLEARANCE_PATTERN = re.compile(r"\b(security|secret|top secret|facility|personnel)\s+clearance\b"
                               r"|\bTS/SCI\b|\bclearance (is )?required\b", re.I)
CERT_PATTERNS = {"AS9100": re.compile(r"\bAS\s?9100", re.I), "ISO 9001": re.compile(r"\bISO\s?9001", re.I),
                 "ITAR registration": re.compile(r"\bITAR\b", re.I),
                 "CMMC": re.compile(r"\bCMMC\b", re.I)}


def _psc_points(code: str | None, mine: list[str]) -> tuple[int, str | None, str | None]:
    """(points, up reason, down reason) for the product/service code."""
    if not mine or not code:
        return 5, None, None  # nothing to compare: small neutral credit
    code = code.upper()
    best = 0
    for m in (c.upper() for c in mine):
        if code == m:
            best = max(best, 15)
        elif code.startswith(m):
            best = max(best, 12)
        elif code[:2] == m[:2]:
            best = max(best, 7)
    if best >= 12:
        return best, f"Product/service code {psc_label(code)} is one of yours", None
    if best:
        return best, f"Product/service code {psc_label(code)} is close to yours", None
    return 0, None, f"Product/service code {psc_label(code)} isn't one of yours"


def _time_points(deadline, now) -> tuple[int, str | None]:
    if not deadline:
        return 3, None
    d = days_until(deadline, now)
    if d >= 14:
        return 5, None
    if d >= 7:
        return 3, None
    if d >= 3:
        return 1, f"Only {d} days left to respond"
    return 0, ("Deadline soon: less than a day left" if d == 0
               else f"Deadline soon: {d} day{'s' if d != 1 else ''} left")


def _maker_boost(opp: dict, text: str) -> tuple[int, list[str]]:
    """Signals that a posting is a defense parts buy a small manufacturer could win."""
    pts, why = 0, []
    psc = (opp.get("psc_code") or "").strip()
    if psc[:2].isdigit() and int(psc[:2]) >= 10:
        pts += 3
        why.append("a product buy")
    if (opp.get("agency") or "").upper().startswith("DEPT OF DEFENSE"):
        pts += 2
        why.append("a Defense buyer")
    if NSN_PATTERN.search(text):
        pts += 2
        why.append("lists stock (NSN) part numbers")
    if DRAWING_PATTERN.search(text):
        pts += 2
        why.append("mentions drawings")
    qty = [int(q) for q in QTY_PATTERN.findall(text)]
    if qty and max(qty) <= 100:
        pts += 1
        why.append("small quantity")
    return min(pts, MAKER_BOOST_MAX), why


def explain(opp: dict, profile: dict, eligible_codes: set[str], now: datetime,
            learned=None) -> dict:
    """Score one posting and explain every point: parts, ups, downs, caps and badges."""
    from feedback import nudge  # here to keep imports simple at the top
    out = {"score": 0, "parts": {}, "adjust": {}, "ups": [], "downs": [], "notes": [], "caps": [],
           "eligible": True, "ineligible_reason": None, "hidden_reason": None}
    title, desc = opp.get("title") or "", opp.get("description") or ""
    text = f"{title}\n{desc}"

    # "Never show me" rules hide a posting but still score it, so the reason is visible.
    for word in profile.get("exclude_words", []):
        if re.search(r"\b" + re.escape(word) + r"\b", text, re.I):
            out["hidden_reason"] = f'Contains "{word}", which is on your never-show list'
            break
    for ag in profile.get("exclude_agencies", []):
        if ag.strip() and ag.strip().lower() in (opp.get("agency") or "").lower():
            out["hidden_reason"] = f'From {ag}, which is on your never-show list'
            break

    # Set-aside eligibility comes first: it decides the badge even for closed postings.
    code = opp.get("set_aside_code")
    if code and code != "NONE" and code not in eligible_codes:
        cert = CODE_TO_CERT.get(code)
        short = SHORT_CERT.get(cert, opp.get("set_aside") or code)
        out["eligible"] = False
        out["ineligible_reason"] = f"{short} only, and you're not {short}"

    deadline = parse_deadline(opp.get("response_deadline"))
    if deadline and deadline < now:
        out["downs"] = ["Response deadline has passed"]
        out["caps"].append("Deadline passed: score 0")
        return out

    parts = out["parts"]
    # Industry
    my_naics = list(profile["naics_codes"])
    if profile.get("primary_naics") and profile["primary_naics"] not in my_naics:
        my_naics.append(profile["primary_naics"])  # the primary code always counts
    n_raw, n_why = naics_points(opp.get("naics_code"), my_naics)
    parts["naics"] = round(n_raw * WEIGHTS["naics"] / 40)
    if n_why:
        if profile.get("primary_naics") and opp.get("naics_code") == profile["primary_naics"]:
            n_why = f"NAICS {naics_label(opp['naics_code'])} is your primary code"
        out["ups"].append(n_why)
    elif opp.get("naics_code"):
        out["downs"].append(f"NAICS {naics_label(opp['naics_code'])} isn't one of your codes")

    # Product/service code
    parts["psc"], p_up, p_down = _psc_points(opp.get("psc_code"), profile.get("psc_codes", []))
    out["ups"] += [p_up] if p_up else []
    out["downs"] += [p_down] if p_down else []

    # Keywords and processes
    k_raw, k_hits = keyword_points(title, desc, profile["keywords"])
    pr_raw, pr_hits = keyword_points(title, desc, profile.get("processes", []))
    parts["keywords"] = min(WEIGHTS["keywords"], round((k_raw + pr_raw) * WEIGHTS["keywords"] / 30))
    if k_hits:
        out["ups"].append("Keyword match: " + ", ".join(k_hits))
    if pr_hits:
        out["ups"].append("Mentions your processes: " + ", ".join(pr_hits))
    if (profile["keywords"] or profile.get("processes")) and not (k_hits or pr_hits):
        out["downs"].append("None of your keywords appear" + ("" if desc else " in the title"))

    # Set-aside points
    if not code or code == "NONE":
        parts["set_aside"] = 8
        out["ups"].append("Open to all businesses (no set-aside)")
    elif out["eligible"]:
        parts["set_aside"] = 15
        out["ups"].append(f"Set aside for {SHORT_CERT.get(CODE_TO_CERT.get(code), opp.get('set_aside') or code)}: you qualify")
    else:
        parts["set_aside"] = 0
        out["downs"].append(out["ineligible_reason"])

    # Location
    state = opp.get("pop_state")
    if not profile["states"]:
        parts["location"] = 10
    elif not state:
        parts["location"] = 5  # SAM often leaves location blank; don't punish that
    elif state in profile["states"]:
        parts["location"] = 10
        out["ups"].append(f"Work is in {state}, one of your states")
    else:
        parts["location"] = 0
        out["downs"].append(f"Work is in {state}, outside your states")

    # Time left
    parts["time"], t_down = _time_points(deadline, now)
    out["downs"] += [t_down] if t_down else []

    # ---- Adjustments ----
    adjust = out["adjust"]
    if is_maker(profile):
        boost, why = _maker_boost(opp, text)
        if boost:
            adjust["maker"] = boost
            out["ups"].append("Defense parts buy: " + ", ".join(why))
            if (opp.get("agency") or "").upper().find("DEFENSE LOGISTICS") >= 0 or "DLA" in (opp.get("agency") or "").upper():
                out["notes"].append("Many Defense Logistics Agency parts buys also appear on DLA DIBBS "
                                    "(dibbs.bsm.dla.mil), which is worth checking too.")

    req = 0
    if CLEARANCE_PATTERN.search(text):
        if profile.get("has_clearance"):
            out["ups"].append("Mentions a security clearance, and you have one")
        else:
            req -= 10
            out["downs"].append("Needs a security clearance, and your profile says you don't have one")
    held = " ".join(profile.get("quality_certs", [])).upper()
    missing = 0
    for cert, pattern in CERT_PATTERNS.items():
        if pattern.search(text):
            if cert.split()[0].upper() in held:
                out["ups"].append(f"Asks for {cert}, which you have")
            else:
                missing += 5
                out["downs"].append(f"Asks for {cert}, which isn't in your profile")
    req -= min(missing, 10)
    from clean import dollar_amounts, money
    amounts = dollar_amounts(text)
    if amounts:
        big = max(amounts)
        if profile.get("max_contract_size") and big > profile["max_contract_size"]:
            req -= 5
            out["downs"].append(f"Mentions {money(big)}, above your {money(profile['max_contract_size'])} maximum")
        elif profile.get("min_contract_size") and big < profile["min_contract_size"]:
            req -= 5
            out["downs"].append(f"Mentions {money(big)}, below your {money(profile['min_contract_size'])} minimum")
    if req:
        adjust["requirements"] = req

    fb_pts, fb_why = nudge(opp, learned)
    if fb_pts:
        adjust["feedback"] = fb_pts
        (out["ups"] if fb_pts > 0 else out["downs"]).append(fb_why)

    total = sum(parts.values()) + sum(adjust.values())

    # ---- Caps (from v1) ----
    relevance = (parts["naics"] if n_why else 0) + (parts["psc"] if p_up else 0) + parts["keywords"]
    if relevance == 0 and total > NO_FIT_CAP:
        total = NO_FIT_CAP
        out["caps"].append(f"No industry, product or keyword fit: capped at {NO_FIT_CAP}")
    if not out["eligible"] and total > NOT_ELIGIBLE_CAP:
        total = NOT_ELIGIBLE_CAP
        out["caps"].append(f"Not eligible: capped at {NOT_ELIGIBLE_CAP}")
    if looks_sole_source(title, desc):
        if total > SOLE_SOURCE_CAP:
            out["caps"].append(f"Sole-source notice: capped at {SOLE_SOURCE_CAP}")
        total = min(total, SOLE_SOURCE_CAP)
        out["downs"].insert(0, "Sole-source notice: the agency plans to give this to a specific company. "
                               "You can still send a capability statement if you could do the work.")
    out["score"] = max(0, min(100, total))
    return out


def reasons_list(ex: dict) -> list[str]:
    """Flat list of reasons, in the v1 format other code and old rows use."""
    downs = ex["downs"]
    sole = [d for d in downs if d.startswith("Sole-source")]
    return sole + ex["ups"] + [d for d in downs if not d.startswith("Sole-source")]


def score_posting(opp: dict, profile: dict, eligible_codes: set[str], now: datetime,
                  learned=None) -> tuple[int, list[str]]:
    """Score and reasons for one posting (kept for code that only needs these two)."""
    ex = explain(opp, profile, eligible_codes, now, learned)
    return ex["score"], reasons_list(ex)


def score_all() -> int:
    """Re-score every posting for the profile. Returns how many were scored (0 if no profile).

    Runs after each pull and when the profile is saved, never when a page loads.
    """
    from feedback import learned_weights
    init_db()
    profile = load_profile()
    if not profile:
        return 0
    eligible = set_aside_codes(profile["set_asides"])
    now = datetime.now(timezone.utc)
    with get_conn() as conn:
        learned = learned_weights(conn, profile["id"])
        opps = conn.execute(
            """SELECT notice_id, title, description, naics_code, set_aside_code, set_aside,
                      pop_state, response_deadline, notice_type, psc_code, agency FROM opportunities"""
        ).fetchall()
        rows = []
        for o in opps:
            if not is_biddable(o["notice_type"]):
                continue  # award notices and justifications: nothing to bid on, so no fit score
            ex = explain(dict(o), profile, eligible, now, learned)
            breakdown = {k: ex[k] for k in ("parts", "adjust", "ups", "downs", "notes", "caps")}
            rows.append((profile["id"], o["notice_id"], ex["score"], json.dumps(reasons_list(ex)),
                         json.dumps(breakdown), 1 if ex["eligible"] else 0, ex["ineligible_reason"],
                         ex["hidden_reason"]))
        conn.execute("DELETE FROM matches WHERE company_id = ?", (profile["id"],))
        conn.executemany(
            """INSERT INTO matches (company_id, opportunity_id, fit_score, reasons, breakdown, eligible,
                                    ineligible_reason, hidden_reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            rows,
        )
    return len(rows)


if __name__ == "__main__":
    n = score_all()
    print(f"Scored {n} postings." if n else "No company profile yet. Fill one in on the Profile page.")
