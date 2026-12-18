"""Download code names (NAICS, PSC) from USAspending and save them as small CSVs in data/.

Run rarely, by hand:  python tools/fetch_reference_data.py
USAspending's API is free and needs no key. This makes 6 calls.

Also builds data/set_asides.csv from the set-aside descriptions SAM.gov itself put in
our database (so no name is ever made up).

Pass --cache DIR to reuse JSON already downloaded into DIR (naics_<letter>.json,
psc_tree.json) instead of calling the API again.
"""

import argparse
import csv
import json
import sqlite3
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
API = "https://api.usaspending.gov/api/v2/references"
PSC_TIERS = {"Product", "Service", "Research and Development"}


def get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "contract-finder", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read())


def load(cache: Path | None, name: str, url: str) -> dict:
    if cache and (cache / name).exists():
        return json.loads((cache / name).read_text())
    return get_json(url)


def naics_rows(cache: Path | None) -> list[tuple[str, str]]:
    """The NAICS endpoint only searches, so search each vowel; together they cover every name."""
    names: dict[str, tuple[str, bool]] = {}

    def walk(nodes):
        for n in nodes or []:
            retired = bool(n.get("year_retired"))
            code, desc = n["naics"], n["naics_description"].strip()
            # When a code was reused, keep the current (not retired) name.
            if code not in names or (names[code][1] and not retired):
                names[code] = (desc, retired)
            walk(n.get("children"))

    for letter in "aeiou":
        walk(load(cache, f"naics_{letter}.json", f"{API}/naics/?filter={letter}")["results"])
    return sorted((code, desc) for code, (desc, _) in names.items())


def psc_rows(cache: Path | None) -> list[tuple[str, str]]:
    out: dict[str, str] = {}

    def walk(nodes):
        for n in nodes or []:
            if n["id"] not in PSC_TIERS and n.get("description"):
                out[n["id"]] = n["description"].strip()
            walk(n.get("children"))

    walk(load(cache, "psc_tree.json", f"{API}/filter_tree/psc/?depth=-1")["results"])
    return sorted(out.items())


def set_aside_rows() -> list[tuple[str, str]]:
    conn = sqlite3.connect(ROOT / "contract_finder.db")
    rows = conn.execute("""SELECT set_aside_code, MIN(set_aside) FROM opportunities
                           WHERE set_aside_code IS NOT NULL AND set_aside IS NOT NULL
                           GROUP BY 1 ORDER BY 1""").fetchall()
    return [(c, d) for c, d in rows]


def write(name: str, header: tuple[str, str], rows: list[tuple[str, str]]) -> None:
    DATA.mkdir(exist_ok=True)
    with open(DATA / name, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    print(f"Wrote {len(rows)} rows to data/{name}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache", type=Path, help="folder with already-downloaded JSON")
    args = ap.parse_args()
    write("naics.csv", ("code", "name"), naics_rows(args.cache))
    write("psc.csv", ("code", "name"), psc_rows(args.cache))
    write("set_asides.csv", ("code", "name"), set_aside_rows())


if __name__ == "__main__":
    sys.exit(main())
