"""Build test fixtures from the local database. Makes 0 API calls.

Run once with:  python tests/build_fixtures.py
It writes tests/fixtures/postings.json (about 80 real SAM.gov records, raw JSON)
and tests/fixtures/descriptions.json (the descriptions already downloaded).

The picks are deterministic (sorted by notice ID), so re-running gives the same files
as long as the database hasn't changed.
"""

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).parent / "fixtures"


def main() -> None:
    conn = sqlite3.connect(ROOT / "contract_finder.db")
    conn.row_factory = sqlite3.Row
    picked: dict[str, dict] = {}

    def take(sql: str, limit: int) -> None:
        for r in conn.execute(sql + f" ORDER BY notice_id LIMIT {limit}"):
            picked.setdefault(r["notice_id"], json.loads(r["raw_json"]))

    base = "SELECT notice_id, raw_json FROM opportunities WHERE "
    # A spread of every notice type we have.
    for t in ("Solicitation", "Combined Synopsis/Solicitation", "Presolicitation",
              "Sources Sought", "Special Notice"):
        take(base + f"notice_type = '{t}'", 7)
    # Every set-aside code, a few each.
    for (code,) in conn.execute("SELECT DISTINCT set_aside_code FROM opportunities "
                                "WHERE set_aside_code IS NOT NULL"):
        take(base + f"set_aside_code = '{code}'", 2)
    # Amendments: notices sharing a solicitation number (take whole groups).
    take(base + """solicitation_number IN (
                SELECT solicitation_number FROM opportunities
                WHERE COALESCE(solicitation_number, '') <> ''
                GROUP BY 1 HAVING COUNT(*) > 1 ORDER BY 1 LIMIT 5)""", 12)
    # With and without a product/service code, attachments, past deadlines.
    take(base + "raw_json NOT LIKE '%\"classificationCode\": \"%'", 4)
    take(base + "raw_json LIKE '%\"resourceLinks\": [%'", 4)
    take(base + "response_deadline < '2026-12-18'", 5)
    take(base + "response_deadline IS NULL", 2)
    take(base + "pop_state IS NULL", 2)
    # Sole-source wording in titles.
    take(base + "title LIKE '%sole source%' OR title LIKE '%intent to%'", 4)
    # Product (manufacturing) buys: PSC starting with a digit.
    take(base + "raw_json LIKE '%\"classificationCode\": \"5%'", 4)
    # The postings whose description is saved.
    take(base + "description IS NOT NULL", 2)

    records = list(picked.values())

    # Synthetic Award and Justification notices (copies with the type changed), so tests
    # can check those types are never scored. Marked so nobody mistakes them for real.
    for src, new_type in ((records[0], "Award Notice"), (records[1], "Justification")):
        fake = dict(src)
        fake["noticeId"] = "synthetic" + new_type.split()[0].lower() + src["noticeId"][:20]
        fake["type"] = new_type
        fake["_synthetic"] = True
        records.append(fake)

    descriptions = {r["notice_id"]: r["description"] for r in conn.execute(
        "SELECT notice_id, description FROM opportunities WHERE description IS NOT NULL")}

    OUT.mkdir(exist_ok=True)
    (OUT / "postings.json").write_text(json.dumps(records, indent=1), encoding="utf-8")
    (OUT / "descriptions.json").write_text(json.dumps(descriptions, indent=1), encoding="utf-8")
    print(f"Wrote {len(records)} postings and {len(descriptions)} descriptions to {OUT}")


if __name__ == "__main__":
    sys.exit(main())
