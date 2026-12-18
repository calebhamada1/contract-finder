"""Agency forecasts: planned purchases, imported from a spreadsheet, scored against your profile.

Agencies publish what they plan to buy months ahead, but there's no single reliable data feed: GSA's
forecast tool and each agency's own forecast page export spreadsheets in their own layouts. So you
download a spreadsheet (CSV or Excel .xlsx) and upload it on the Forecasts page. We:
  1. find the header row (it isn't always row 1),
  2. guess which column is the title, NAICS, agency, value, date... (you can correct the guesses),
  3. save each row, score it like a posting, and
  4. flag a forecast once a matching posting appears on SAM.gov.
Excel files are read with the standard library (an .xlsx is a zip of XML files), so no extra dependency.
"""

import csv
import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timezone
from xml.etree import ElementTree

from company import load_profile, set_aside_codes
from db import get_conn, init_db
from feedback import words

MAX_ROWS = 5000
MAX_BYTES = 15 * 1024 * 1024

# Our fields, and header words that usually mean them (checked in order; first match wins).
FIELDS = {
    "title": ["title", "requirement", "project name", "acquisition name", "short description", "name"],
    "description": ["description", "requirement description", "summary", "scope", "details"],
    "naics": ["naics"],
    "psc": ["psc", "product service code", "product/service", "fsc"],
    "agency": ["agency", "department", "organization", "component", "bureau"],
    "office": ["office", "contracting office", "buying office", "activity", "division"],
    "value": ["value", "dollar", "amount", "estimated cost", "range", "price"],
    "award_date": ["award date", "anticipated award", "estimated award", "award quarter", "award fy",
                   "solicitation date", "release date", "anticipated solicitation", "quarter", "date", "fiscal"],
    "set_aside": ["set aside", "set-aside", "socioeconomic", "small business program", "competition",
                  "acquisition strategy", "small business"],
    "contract_type": ["contract type", "vehicle", "type of contract", "award type", "instrument"],
    "place": ["place of performance", "location", "state", "city"],
    "contact": ["poc", "point of contact", "contact", "email", "small business specialist"],
    "ref": ["forecast id", "id", "apfs", "record", "tracking number", "reference"],
}
LABELS = {"title": "Title", "description": "Description", "naics": "NAICS code", "psc": "Product/service code",
          "agency": "Agency", "office": "Office", "value": "Estimated value", "award_date": "Expected date",
          "set_aside": "Set-aside", "contract_type": "Contract type", "place": "Place", "contact": "Contact",
          "ref": "Forecast ID"}


class ForecastError(Exception):
    """A friendly message for the Forecasts page."""


# ---------- reading files ----------

def _xlsx_rows(data: bytes) -> list[list[str]]:
    """Rows of the first sheet of an .xlsx file, as text."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ElementTree.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
        sheets = sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        if not sheets:
            raise ForecastError("That Excel file has no sheets I can read.")
        root = ElementTree.fromstring(z.read(sheets[0]))
    rows = []
    for row in root.iter(f"{{{ns['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", ns):
            ref = c.get("r", "")
            letters = re.match(r"[A-Z]+", ref)
            col = 0
            for ch in (letters.group(0) if letters else ""):
                col = col * 26 + (ord(ch) - 64)
            col = col - 1 if col else len(cells)
            kind, v = c.get("t"), c.find("m:v", ns)
            if kind == "s" and v is not None:
                text = shared[int(v.text)] if v.text and int(v.text) < len(shared) else ""
            elif kind == "inlineStr":
                text = "".join(t.text or "" for t in c.iter(f"{{{ns['m']}}}t"))
            else:
                text = v.text if v is not None and v.text else ""
            cells[col] = text.strip()
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
        if len(rows) > MAX_ROWS + 20:
            break
    return rows


def read_rows(data: bytes, file_name: str) -> list[list[str]]:
    if len(data) > MAX_BYTES:
        raise ForecastError("That file is over 15 MB. Filter it down (for example, to your NAICS codes) and try again.")
    name = file_name.lower()
    if name.endswith(".xlsx"):
        try:
            return _xlsx_rows(data)
        except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, ValueError) as e:
            raise ForecastError("I couldn't read that Excel file. Try saving it as .xlsx or .csv again.") from e
    if name.endswith(".xls"):
        raise ForecastError("Old Excel (.xls) files aren't supported. In Excel, use Save As > .xlsx or .csv.")
    if name.endswith((".csv", ".txt")):
        text = data.decode("utf-8-sig", "replace")
        dialect = csv.excel_tab if text.count("\t") > text.count(",") else csv.excel
        return [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)]
    raise ForecastError("Upload a .csv or .xlsx file.")


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9/ ]+", " ", (h or "").lower())).strip()


def _has(header: str, key: str) -> bool:
    """Whole-word match, so "id" doesn't match "Division" and "naics" matches "NAICS Code"."""
    return re.search(rf"\b{re.escape(key)}\b", header) is not None


def header_row(rows: list[list[str]]) -> int:
    """Index of the header row: the first of the top 15 rows that names at least 3 known columns."""
    best, best_hits = 0, 0
    for i, row in enumerate(rows[:15]):
        hits = sum(1 for cell in row if cell and any(_has(_norm(cell), k) for keys in FIELDS.values() for k in keys))
        if hits >= 3 and hits > best_hits:
            best, best_hits = i, hits
            break
    return best


def guess_mapping(headers: list[str]) -> dict[str, int | None]:
    """field -> column index. Each column is used for at most one field."""
    used, mapping = set(), {}
    normed = [_norm(h) for h in headers]
    # Most specific fields first, so "NAICS Description" goes to naics before description grabs it.
    for field in ["naics", "psc", "ref", "set_aside", "contract_type", "award_date", "value", "contact", "office",
                  "agency", "place", "title", "description"]:
        mapping[field] = None
        for key in FIELDS[field]:
            hits = [i for i, h in enumerate(normed) if i not in used and _has(h, key)]
            # "NAICS Code" beats "NAICS Description" for codes
            hit = next((i for i in hits if "description" not in normed[i]), hits[0] if hits else None)
            if hit is not None:
                mapping[field] = hit
                used.add(hit)
                break
    return mapping


# ---------- cleaning values ----------

SET_ASIDE_RULES = [  # (words in the text, SAM.gov set-aside code)
    (("service-disabled", "service disabled", "sdvosb"), "SDVOSBC"),
    (("edwosb", "economically disadvantaged"), "EDWOSB"),
    (("wosb", "women"), "WOSB"),
    (("8(a)", "8a "), "8A"),
    (("hubzone", "hub zone"), "HZC"),
    (("veteran", "vosb"), "VSA"),
    (("isbee", "indian"), "ISBEE"),
    (("full and open", "unrestricted", "not set aside", "no set aside", "none", "other than small"), "NONE"),
    (("small business", "total small", "partial small", "sb set"), "SBA"),
]


def set_aside_code(text: str) -> str | None:
    t = f" {(text or '').lower()} "
    for keys, code in SET_ASIDE_RULES:
        if any(k in t for k in keys):
            return code
    return None


def money_range(text: str) -> tuple[float | None, float | None]:
    """'$1M - $5M', '$250,000', '1.5 million', 'Between $25K and $100K' -> (low, high) in dollars."""
    vals = []
    for dollar, num, unit in re.findall(r"(\$?)\s*(\d[\d,]*\.?\d*)\s*(k|m|b|thousand|million|billion)?\b",
                                        (text or "").lower()):
        try:
            v = float(num.replace(",", ""))
        except ValueError:
            continue
        if not dollar and not unit and (v < 1000 or 1900 <= v <= 2100):
            continue   # "FY 2027", "Q3": not money
        v *= {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}.get(unit or "", 1)
        vals.append(v)
    if not vals:
        return None, None
    return min(vals), max(vals)


def naics_code(text: str) -> str | None:
    m = re.search(r"\b(\d{6})\b", text or "")
    return m.group(1) if m else None


def _row_key(rec: dict) -> str:
    base = "|".join((rec.get(k) or "").strip().lower() for k in ("ref", "agency", "title", "naics"))
    return hashlib.sha1(base.encode()).hexdigest()[:16]


def records(rows: list[list[str]], header: int, mapping: dict) -> list[dict]:
    """Turn spreadsheet rows into forecast records using the column mapping. Skips rows without a title."""
    out = []
    for row in rows[header + 1: header + 1 + MAX_ROWS]:
        def cell(field):
            i = mapping.get(field)
            return row[i].strip() if i is not None and i < len(row) and row[i] else ""
        rec = {f: cell(f) for f in FIELDS}
        if not rec["title"]:
            rec["title"] = rec["description"][:120]
        if not rec["title"]:
            continue
        rec["naics"] = naics_code(rec["naics"]) or naics_code(rec["title"]) or ""
        lo, hi = money_range(rec["value"])
        rec["value_low"], rec["value_high"] = lo, hi
        rec["set_aside_code"] = set_aside_code(rec["set_aside"])
        rec["raw"] = dict(zip(rows[header], row))
        rec["row_key"] = _row_key(rec)
        out.append(rec)
    return out


# ---------- saving and scoring ----------

def save(recs: list[dict], file_name: str) -> dict:
    """Insert new forecasts and update ones seen before (same ID/agency/title/NAICS). Returns counts."""
    init_db()
    new = updated = 0
    with get_conn() as conn:
        for r in recs:
            exists = conn.execute("SELECT 1 FROM forecasts WHERE row_key=?", (r["row_key"],)).fetchone()
            conn.execute(
                """INSERT INTO forecasts (row_key, source_file, ref, agency, office, title, description, naics, psc,
                       value_text, value_low, value_high, award_date, set_aside, set_aside_code, contract_type,
                       place, contact, raw)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(row_key) DO UPDATE SET source_file=excluded.source_file, office=excluded.office,
                       description=excluded.description, psc=excluded.psc, value_text=excluded.value_text,
                       value_low=excluded.value_low, value_high=excluded.value_high, award_date=excluded.award_date,
                       set_aside=excluded.set_aside, set_aside_code=excluded.set_aside_code,
                       contract_type=excluded.contract_type, place=excluded.place, contact=excluded.contact,
                       raw=excluded.raw, updated_at=CURRENT_TIMESTAMP""",
                (r["row_key"], file_name, r["ref"], r["agency"], r["office"], r["title"], r["description"],
                 r["naics"], r["psc"], r["value"], r["value_low"], r["value_high"], r["award_date"], r["set_aside"],
                 r["set_aside_code"], r["contract_type"], r["place"], r["contact"], json.dumps(r["raw"])))
            if exists:
                updated += 1
            else:
                new += 1
    return {"new": new, "updated": updated}


def _as_posting(f: dict) -> dict:
    """A forecast row shaped like a posting, so the regular score can judge it."""
    place = (f.get("place") or "").upper()
    state = next((s for s in re.findall(r"\b([A-Z]{2})\b", place)), None)
    return {"notice_id": f"forecast-{f['id']}", "title": f["title"], "description": f.get("description") or "",
            "naics_code": f.get("naics") or None, "psc_code": f.get("psc") or None,
            "set_aside_code": f.get("set_aside_code"), "set_aside": f.get("set_aside"),
            "pop_state": state, "response_deadline": None, "agency": f.get("agency") or "",
            "notice_type": "Forecast"}


def scored(company_id: int | None = None, now: datetime | None = None) -> list[dict]:
    """Every saved forecast with a fit score and reasons, best first. Computed on the fly (cheap)."""
    from scoring import explain
    init_db()
    profile = load_profile()
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM forecasts")]
    if not profile:
        return rows
    codes = set_aside_codes(profile["set_asides"])
    now = now or datetime.now(timezone.utc)
    posted = posted_matches(rows)
    for f in rows:
        ex = explain(_as_posting(f), profile, codes, now)
        f["score"], f["ups"], f["downs"], f["eligible"] = ex["score"], ex["ups"], ex["downs"], ex["eligible"]
        f["posted"] = posted.get(f["id"])
    return sorted(rows, key=lambda f: (-f.get("score", 0), f["title"]))


def posted_matches(rows: list[dict]) -> dict[int, dict]:
    """forecast id -> the SAM.gov posting it most likely became (same NAICS, similar title), if any.

    "Similar" = at least half, and at least two, of the forecast's meaningful title words appear in the
    posting title.
    """
    out = {}
    by_naics: dict = {}
    with get_conn() as conn:
        for f in rows:
            if not f.get("naics"):
                continue
            if f["naics"] not in by_naics:
                by_naics[f["naics"]] = conn.execute(
                    "SELECT notice_id, title, posted_date FROM opportunities WHERE naics_code=? AND is_latest=1",
                    (f["naics"],)).fetchall()
            fw = words(f["title"])
            if len(fw) < 2:
                continue
            best, best_share = None, 0.0
            for p in by_naics[f["naics"]]:
                shared = len(fw & words(p["title"]))
                share = shared / len(fw)
                if shared >= 2 and share > best_share:   # one shared word ("janitorial") isn't enough
                    best, best_share = p, share
            if best is not None and best_share >= 0.5:
                out[f["id"]] = {"notice_id": best["notice_id"], "title": best["title"], "posted": best["posted_date"]}
    return out


def clear(file_name: str | None = None) -> int:
    """Remove imported forecasts (all, or one file's). Returns how many."""
    with get_conn() as conn:
        if file_name:
            return conn.execute("DELETE FROM forecasts WHERE source_file=?", (file_name,)).rowcount
        return conn.execute("DELETE FROM forecasts").rowcount


def files() -> list[tuple[str, int, str]]:
    """(file name, rows, last imported) for each imported file."""
    init_db()
    with get_conn() as conn:
        return [tuple(r) for r in conn.execute(
            "SELECT source_file, COUNT(*), MAX(updated_at) FROM forecasts GROUP BY source_file ORDER BY 3 DESC")]
