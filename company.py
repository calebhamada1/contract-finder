"""Company profile: load/save, plus the choices the profile form offers.

Version 1 has a single shared profile (id = 1).
"""

import re

from db import get_conn, init_db

PROFILE_ID = 1

# Certifications a company can hold -> the SAM.gov set-aside codes they qualify for.
CERTIFICATIONS = {
    "Small Business": ["SBA", "SBP"],
    "8(a)": ["8A", "8AN"],
    "HUBZone": ["HZC", "HZS"],
    "Service-Disabled Veteran-Owned (SDVOSB)": ["SDVOSBC", "SDVOSBS"],
    "Veteran-Owned (VA set-asides)": ["VSA", "VSS"],
    "Women-Owned (WOSB)": ["WOSB", "WOSBSS"],
    "Economically Disadvantaged Women-Owned (EDWOSB)": ["EDWOSB", "EDWOSBSS"],
    "Indian Economic Enterprise (IEE / ISBEE)": ["IEE", "ISBEE"],
}

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "PR": "Puerto Rico", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "GU": "Guam", "VI": "U.S. Virgin Islands",
}


def split_list(text: str) -> list[str]:
    """Turn 'a, b\nc' into ['a', 'b', 'c'] (commas or new lines), dropping blanks and repeats."""
    seen, out = set(), []
    for part in re.split(r"[,\n;]+", text or ""):
        part = part.strip()
        if part and part.lower() not in seen:
            seen.add(part.lower())
            out.append(part)
    return out


def parse_naics(text: str) -> tuple[list[str], list[str]]:
    """Return (valid codes, invalid entries). Valid = 2 to 6 digits."""
    good, bad = [], []
    for item in split_list(text):
        (good if re.fullmatch(r"\d{2,6}", item) else bad).append(item)
    return good, bad


# Quality and security certifications (not set-asides). CMMC levels are listed one by one.
QUALITY_CERTS = ["ISO 9001", "AS9100", "ITAR registration", "CMMC Level 1", "CMMC Level 2", "CMMC Level 3"]

# Common machines and processes for makers. Users can type others too.
PROCESSES = ["CNC machining", "CNC milling", "CNC turning", "welding", "fabrication", "sheet metal",
             "composites", "casting", "forging", "machining", "assembly", "3D printing", "painting",
             "coating", "heat treating", "wire harness", "cable assembly", "injection molding",
             "electronics assembly", "printed circuit board"]

LIST_FIELDS = ("naics_codes", "keywords", "set_asides", "states", "psc_codes", "processes",
               "quality_certs", "exclude_words", "exclude_agencies")


def _to_list(value: str | None) -> list[str]:
    return [v for v in (value or "").split(",") if v]


def load_profile() -> dict | None:
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM companies WHERE id = ?", (PROFILE_ID,)).fetchone()
    if not row:
        return None
    p = dict(row)
    for key in LIST_FIELDS:
        p[key] = _to_list(p.get(key))
    p["has_clearance"] = bool(p.get("has_clearance"))
    # The primary NAICS is the first code unless one was picked.
    if not p.get("primary_naics") and p["naics_codes"]:
        p["primary_naics"] = p["naics_codes"][0]
    return p


def is_maker(profile: dict) -> bool:
    """Companies that make things: they list a product code (PSC starting with a digit) or a process.

    Only makers get the defense-manufacturer boost; an IT company never gets a parts-buy boost.
    """
    return bool(profile.get("processes")) or any(c[:1].isdigit() for c in profile.get("psc_codes", []))


def save_profile_extras(primary_naics=None, psc_codes=(), processes=(), quality_certs=(),
                        has_clearance=False, exclude_words=(), exclude_agencies=()) -> None:
    """Save the Step 3 profile fields (call after save_profile)."""
    init_db()
    clean = lambda items: ",".join(i.replace(",", " ").strip() for i in items if i.strip())  # noqa: E731
    with get_conn() as conn:
        conn.execute(
            """UPDATE companies SET primary_naics=?, psc_codes=?, processes=?, quality_certs=?,
                      has_clearance=?, exclude_words=?, exclude_agencies=? WHERE id=?""",
            (primary_naics or None, clean(psc_codes), clean(processes), clean(quality_certs),
             1 if has_clearance else 0, clean(exclude_words), clean(exclude_agencies), PROFILE_ID),
        )


def save_profile(name, description, naics_codes, keywords, certifications, states,
                 min_size, max_size) -> None:
    init_db()
    values = {
        "id": PROFILE_ID,
        "name": name.strip(),
        "description": description.strip(),
        "naics_codes": ",".join(naics_codes),
        "keywords": ",".join(k.replace(",", " ") for k in keywords),
        "set_asides": ",".join(certifications),
        "states": ",".join(states),
        "min_size": min_size or None,
        "max_size": max_size or None,
    }
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO companies (id, name, description, naics_codes, keywords, set_asides,
                                      states, min_contract_size, max_contract_size)
               VALUES (:id, :name, :description, :naics_codes, :keywords, :set_asides,
                       :states, :min_size, :max_size)
               ON CONFLICT(id) DO UPDATE SET
                 name=excluded.name, description=excluded.description,
                 naics_codes=excluded.naics_codes, keywords=excluded.keywords,
                 set_asides=excluded.set_asides, states=excluded.states,
                 min_contract_size=excluded.min_contract_size,
                 max_contract_size=excluded.max_contract_size""",
            values,
        )


# These programs all require being a small business, so holding one also
# qualifies a company for plain small business set-asides.
IMPLIES_SMALL = {"8(a)", "HUBZone", "Service-Disabled Veteran-Owned (SDVOSB)",
                 "Veteran-Owned (VA set-asides)", "Women-Owned (WOSB)",
                 "Economically Disadvantaged Women-Owned (EDWOSB)"}

# Reverse lookup: SAM set-aside code -> certification name (for "why" messages).
CODE_TO_CERT = {code: cert for cert, codes in CERTIFICATIONS.items() for code in codes}


def set_aside_codes(certifications: list[str]) -> set[str]:
    """SAM.gov set-aside codes a company with these certifications can bid on."""
    codes = {code for c in certifications for code in CERTIFICATIONS.get(c, [])}
    if IMPLIES_SMALL & set(certifications):
        codes |= set(CERTIFICATIONS["Small Business"])
    # A woman-owned small business that is also EDWOSB qualifies for WOSB set-asides.
    if "Economically Disadvantaged Women-Owned (EDWOSB)" in certifications:
        codes |= set(CERTIFICATIONS["Women-Owned (WOSB)"])
    return codes
