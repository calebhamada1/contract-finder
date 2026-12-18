"""Score every posting against the company profile (0-100) and explain why.

Points:
    Industry (NAICS)     up to 40
    Keywords             up to 30
    Set-aside            up to 20   (a set-aside you don't qualify for caps the score at 15)
    Location             up to 10
Postings whose response deadline has passed get a score of 0.
Sole-source notices (work already meant for one company) are capped at 25.

Run on its own with:  python scoring.py
"""

import json
import re
from datetime import datetime, timezone

from codes import is_biddable
from company import CODE_TO_CERT, load_profile, set_aside_codes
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


def score_posting(opp: dict, profile: dict, eligible_codes: set[str], now: datetime) -> tuple[int, list[str]]:
    reasons: list[str] = []

    deadline = parse_deadline(opp["response_deadline"])
    if deadline and deadline < now:
        return 0, ["Response deadline has passed"]

    # Industry
    n_pts, n_why = naics_points(opp["naics_code"], profile["naics_codes"])
    if n_why:
        reasons.append(n_why)

    # Keywords
    k_pts, k_hits = keyword_points(opp["title"], opp["description"], profile["keywords"])
    if k_hits:
        reasons.append("Keyword match: " + ", ".join(k_hits))

    # Set-aside
    code = opp["set_aside_code"]
    capped = False
    if not code or code == "NONE":
        s_pts = 10
        reasons.append("Open to all businesses (no set-aside)")
    elif code in eligible_codes:
        s_pts = 20
        reasons.append(f"Set aside for {CODE_TO_CERT.get(code, opp['set_aside'])}: you qualify")
    else:
        s_pts = 0
        capped = True
        reasons.append(f"Set aside for {opp['set_aside'] or code}: you don't qualify")

    # Location
    state = opp["pop_state"]
    if not profile["states"]:
        l_pts = 10
    elif not state:
        l_pts = 5  # SAM often leaves location blank; don't punish that
    elif state in profile["states"]:
        l_pts = 10
        reasons.append(f"Work is in {state}, one of your states")
    else:
        l_pts = 0
        reasons.append(f"Work is in {state}, outside your states")

    # Without any industry or keyword fit, a posting isn't really a match,
    # however well the set-aside and location line up.
    relevance = (n_pts if n_why else 0) + k_pts
    total = n_pts + k_pts + s_pts + l_pts
    if relevance == 0:
        total = min(total, 20)
    if capped:
        total = min(total, NOT_ELIGIBLE_CAP)

    # Sole-source notices announce the work is going to one specific company.
    if looks_sole_source(opp["title"], opp["description"]):
        total = min(total, SOLE_SOURCE_CAP)
        reasons.insert(0, "Sole-source notice: the agency plans to give this to a specific company. "
                          "You can still send a capability statement if you could do the work.")

    if deadline:
        days_left = days_until(deadline, now)
        if days_left <= 3:
            reasons.append("Deadline soon: less than a day left" if days_left == 0
                           else f"Deadline soon: {days_left} day{'s' if days_left != 1 else ''} left")

    return max(0, min(100, total)), reasons


def score_all() -> int:
    """Re-score every posting for the profile. Returns how many were scored (0 if no profile)."""
    init_db()
    profile = load_profile()
    if not profile:
        return 0
    eligible = set_aside_codes(profile["set_asides"])
    now = datetime.now(timezone.utc)
    with get_conn() as conn:
        opps = conn.execute(
            """SELECT notice_id, title, description, naics_code, set_aside_code, set_aside,
                      pop_state, response_deadline, notice_type FROM opportunities"""
        ).fetchall()
        rows = []
        for o in opps:
            if not is_biddable(o["notice_type"]):
                continue  # award notices and justifications: nothing to bid on, so no fit score
            score, reasons = score_posting(dict(o), profile, eligible, now)
            rows.append((profile["id"], o["notice_id"], score, json.dumps(reasons)))
        conn.execute("DELETE FROM matches WHERE company_id = ?", (profile["id"],))
        conn.executemany(
            "INSERT INTO matches (company_id, opportunity_id, fit_score, reasons) VALUES (?, ?, ?, ?)",
            rows,
        )
    return len(rows)


if __name__ == "__main__":
    n = score_all()
    print(f"Scored {n} postings." if n else "No company profile yet. Fill one in on the Profile page.")
