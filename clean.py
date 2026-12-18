"""Cleaning helpers: make SAM.gov's text read like normal English.

SAM writes agency names in ALL CAPS, sometimes backwards ("Veterans Affairs, Department of"),
mixes state names and codes, and buries dollar amounts in free text. Everything that tidies
that up lives here, so every page shows names the same way.
"""

import re

from company import STATES

SMALL_WORDS = {"of", "the", "and", "for", "on", "in", "to", "at", "a", "an"}

# Short words that should stay upper case after title-casing (agency and office names).
KEEP_UPPER = {"US", "USA", "DOD", "VA", "IT", "NASA", "DLA", "GSA", "FBI", "NIH", "CDC", "FAA",
              "NOAA", "USDA", "DHS", "HHS", "EPA", "DOE", "DOT", "DOJ", "IRS", "FEMA", "ICE",
              "USACE", "NAVSEA", "NAVAIR", "NAVFAC", "NAVSUP", "AFLCMC", "II", "III", "IV"}


def nice_case(text: str) -> str:
    """'DEPT OF THE NAVY' -> 'Dept of the Navy' (title case that keeps small words small)."""
    words = text.strip().title().split()
    return " ".join(w.lower() if i and w.lower() in SMALL_WORDS else w for i, w in enumerate(words))


def department_name(name: str) -> str:
    """SAM writes 'Veterans Affairs, Department of' and 'Dept of Defense'. Make them read normally."""
    for tail in (", Department of the", ", Department of"):
        if name.endswith(tail):
            return f"{tail[2:]} {name[: -len(tail)]}"
    return name.replace("Dept of ", "Department of ")


def agency_name(raw: str | None) -> str:
    """One agency level from SAM, cleaned: 'VETERANS AFFAIRS, DEPARTMENT OF' -> 'Department of Veterans Affairs'."""
    if not raw or not raw.strip():
        return ""
    return department_name(nice_case(raw))


def tidy_title(text: str | None) -> str:
    """Posting titles: only fix ALL-CAPS ones (mixed-case titles are left as the agency wrote them)."""
    text = re.sub(r"\s+", " ", (text or "")).strip()
    letters = [c for c in text if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.8:
        words = nice_case(text).split()
        text = " ".join(w.upper() if w.upper().strip("(),.:;-") in KEEP_UPPER else w for w in words)
    return text


# ---- States ---------------------------------------------------------------
_NAME_TO_CODE = {name.lower(): code for code, name in STATES.items()}


def state_code(value: str | None) -> str | None:
    """'Virginia', 'va', ' VA ' -> 'VA'. Anything we don't recognize -> None."""
    if not value:
        return None
    v = value.strip()
    if v.upper() in STATES:
        return v.upper()
    return _NAME_TO_CODE.get(v.lower())


# ---- Dollar amounts -----------------------------------------------------------
_MONEY = re.compile(
    r"\$\s?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*(million|billion|thousand|mil|[mkb])?\b",
    re.IGNORECASE,
)
_SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mil": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}


def dollar_amounts(text: str | None) -> list[float]:
    """Every dollar amount written in the text, as numbers: '$1.2M and $500,000' -> [1200000.0, 500000.0]."""
    out = []
    for whole, frac, unit in _MONEY.findall(text or ""):
        value = float(whole.replace(",", "") + (frac or ""))
        out.append(value * _SCALE.get((unit or "").lower(), 1))
    return out


def money(value: float | int | None) -> str:
    """1234567 -> '$1.2M', 45000 -> '$45K', 950 -> '$950'."""
    if value is None:
        return ""
    v = float(value)
    for limit, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(v) >= limit:
            s = f"{v / limit:.1f}".rstrip("0").rstrip(".")
            return f"${s}{suffix}"
    return f"${v:,.0f}"
