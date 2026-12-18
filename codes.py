"""Turn codes into plain words: NAICS, product/service codes (PSC), set-asides, notice types.

The names come from small CSV files in data/ (see tools/fetch_reference_data.py for where
they came from). If a code isn't in the file we show the code alone; we never guess a name.
"""

import csv
from functools import lru_cache
from pathlib import Path

from clean import nice_case

DATA = Path(__file__).parent / "data"


@lru_cache(maxsize=None)
def _table(name: str) -> dict[str, str]:
    path = DATA / name
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {row["code"]: row["name"] for row in csv.DictReader(f)}


def naics_name(code: str | None) -> str | None:
    return _table("naics.csv").get((code or "").strip()) or None


def psc_name(code: str | None) -> str | None:
    name = _table("psc.csv").get((code or "").strip().upper())
    return nice_case(name) if name else None  # the source writes PSC names in ALL CAPS


def set_aside_name(code: str | None) -> str | None:
    return _table("set_asides.csv").get((code or "").strip().upper()) or None


def label(code: str | None, name: str | None) -> str:
    """'332710 Machine Shops', or just '332710' when we don't know the name."""
    if not code:
        return ""
    return f"{code} {name}" if name else code


def naics_label(code: str | None) -> str:
    return label(code, naics_name(code))


def psc_label(code: str | None) -> str:
    return label(code, psc_name(code))


def all_naics() -> dict[str, str]:
    return dict(_table("naics.csv"))


def all_psc() -> dict[str, str]:
    return {c: nice_case(n) for c, n in _table("psc.csv").items()}


def search_codes(table: dict[str, str], text: str, limit: int = 50) -> list[str]:
    """Codes whose number starts with, or whose name contains, the text ('machine' -> 332710 ...)."""
    t = text.strip().lower()
    if not t:
        return []
    hits = [c for c, n in table.items() if c.lower().startswith(t) or t in n.lower()]
    hits.sort(key=lambda c: (not c.lower().startswith(t), -len(c), c))  # code hits first, then detailed codes
    return hits[:limit]


# ---- Notice types -----------------------------------------------------------
# SAM's own type names -> a short plain-word label and a one-line explanation.
NOTICE_TYPES = {
    "Solicitation": ("Request for bids", "The agency is asking for offers. You can bid."),
    "Combined Synopsis/Solicitation": ("Request for bids", "A short-form request for offers. You can bid."),
    "Presolicitation": ("Coming soon", "Heads-up that a request for bids is on the way."),
    "Sources Sought": ("Market research", "The agency is asking who could do this work. Reply to get noticed."),
    "Special Notice": ("Announcement", "Industry days, events, draft documents or other news."),
    "Award Notice": ("Award", "The contract was already given to a company. Useful history; you can't bid."),
    "Justification": ("No-bid justification",
                      "The agency explains why it bought without competition. You can't bid."),
    "Sale of Surplus Property": ("Surplus sale", "The government is selling property."),
    "Intent to Bundle Requirements (DoD-Funded)": ("Bundling notice",
                                                    "DoD plans to combine smaller buys into one contract."),
}

# Notices you can't bid on: never scored, never shown in Matches. They feed award history.
NOT_BIDDABLE = {"Award Notice", "Justification", "Sale of Surplus Property"}

# SAM.gov search codes ("ptype") for every type we pull.
PTYPES = {"o": "Solicitation", "k": "Combined Synopsis/Solicitation", "p": "Presolicitation",
          "r": "Sources Sought", "s": "Special Notice", "a": "Award Notice", "u": "Justification"}


def notice_label(sam_type: str | None) -> str:
    if not sam_type:
        return "Posting"
    return NOTICE_TYPES.get(sam_type, (sam_type, ""))[0]


def notice_help(sam_type: str | None) -> str:
    return NOTICE_TYPES.get(sam_type or "", ("", ""))[1]


def is_biddable(sam_type: str | None) -> bool:
    return (sam_type or "") not in NOT_BIDDABLE
