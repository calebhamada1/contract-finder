"""Agency forecasts: reading CSV/Excel, guessing columns, saving, scoring and spotting postings."""

import io
import zipfile
from xml.sax.saxutils import escape

import pytest

import forecasts
from db import get_conn

HEADERS = ["Listing ID", "Title", "Description", "Organization", "Contracting Office", "NAICS Code",
           "NAICS Description", "Estimated Contract Value", "Estimated Solicitation Date", "Set Aside Type",
           "Place of Performance State", "Point of Contact"]


def make_rows(naics: str, title: str) -> list[list[str]]:
    return [
        ["FY27 Procurement Forecast (test file)"],          # a title row above the headers, as many agencies do
        [],
        HEADERS,
        ["F-001", title, "Help desk and network support", "Department of Testing", "Office of IT",
         naics, "Computer Systems Design", "$1M - $5M", "Q2 FY2027", "Total Small Business", "VA",
         "pat.example@test.gov"],
        ["F-002", "Bulk road salt", "Salt for winter roads", "Department of Testing", "Facilities",
         "212393", "Salt mining", "$250,000", "Q3 FY2027", "8(a) Competitive", "OH",
         ""],
        ["F-003", "", "", "", "", "", "", "", "", "", "", ""],   # empty row: skipped
    ]


def make_csv(rows) -> bytes:
    import csv
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def make_xlsx(rows) -> bytes:
    """A minimal real .xlsx: shared strings plus one sheet."""
    strings, sheet_rows = [], []
    for r_i, row in enumerate(rows, start=1):
        cells = []
        for c_i, val in enumerate(row):
            if val == "":
                continue
            col = chr(65 + c_i)
            strings.append(val)
            cells.append(f'<c r="{col}{r_i}" t="s"><v>{len(strings) - 1}</v></c>')
        sheet_rows.append(f'<row r="{r_i}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/sharedStrings.xml",
                   f'<sst {ns}>' + "".join(f"<si><t>{escape(s)}</t></si>" for s in strings) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>')
    return buf.getvalue()


@pytest.fixture
def it_naics(it_profile):
    return "541519"   # one of the test IT company's codes


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_reads_and_guesses_columns(kind, loaded_db, it_naics):
    rows = make_rows(it_naics, "IT help desk support services")
    data = make_csv(rows) if kind == "csv" else make_xlsx(rows)
    got = forecasts.read_rows(data, f"forecast.{kind}")
    h = forecasts.header_row(got)
    assert got[h][1] == "Title"
    m = forecasts.guess_mapping(got[h])
    named = {f: (got[h][i] if i is not None else None) for f, i in m.items()}
    assert named["naics"] == "NAICS Code"                    # not "NAICS Description"
    assert named["ref"] == "Listing ID" and named["agency"] == "Organization"
    assert named["office"] == "Contracting Office" and named["value"] == "Estimated Contract Value"
    assert named["award_date"] == "Estimated Solicitation Date" and named["set_aside"] == "Set Aside Type"
    recs = forecasts.records(got, h, m)
    assert [r["ref"] for r in recs] == ["F-001", "F-002"]
    assert recs[0]["value_low"] == 1_000_000 and recs[0]["value_high"] == 5_000_000
    assert recs[0]["set_aside_code"] == "SBA" and recs[1]["set_aside_code"] == "8A"


def test_bad_files_get_friendly_errors():
    with pytest.raises(forecasts.ForecastError, match="xlsx"):
        forecasts.read_rows(b"x", "old.xls")
    with pytest.raises(forecasts.ForecastError):
        forecasts.read_rows(b"not a zip", "broken.xlsx")
    with pytest.raises(forecasts.ForecastError):
        forecasts.read_rows(b"x", "notes.pdf")


@pytest.mark.parametrize("text,expected", [
    ("$1M - $5M", (1e6, 5e6)), ("$250,000", (250_000, 250_000)), ("Between $25K and $100K", (25e3, 100e3)),
    ("1.5 million", (1.5e6, 1.5e6)), ("TBD", (None, None)), ("FY 2027", (None, None)),
])
def test_money_range(text, expected):
    assert forecasts.money_range(text) == expected


def test_save_scores_and_reimport_updates(loaded_db, it_naics):
    rows = make_rows(it_naics, "IT help desk support services")
    h = forecasts.header_row(rows)
    recs = forecasts.records(rows, h, forecasts.guess_mapping(rows[h]))
    assert forecasts.save(recs, "fy27.csv") == {"new": 2, "updated": 0}
    assert forecasts.save(recs, "fy27.csv") == {"new": 0, "updated": 2}    # same file again: no doubles
    items = forecasts.scored()
    assert [f["ref"] for f in items][0] == "F-001"                         # the IT one fits the IT company best
    it, salt = items
    assert it["score"] > salt["score"]
    assert salt["eligible"] is False                                        # 8(a) only; the test company isn't 8(a)
    assert forecasts.files()[0][:2] == ("fy27.csv", 2)
    assert forecasts.clear("fy27.csv") == 2 and forecasts.scored() == []


def test_spots_the_posting_it_became(loaded_db, it_naics):
    with get_conn() as conn:
        opp = conn.execute("SELECT notice_id, title, naics_code FROM opportunities WHERE is_latest=1 "
                           "AND naics_code IS NOT NULL AND length(title) > 20 LIMIT 1").fetchone()
    rows = make_rows(opp["naics_code"], opp["title"])
    h = forecasts.header_row(rows)
    forecasts.save(forecasts.records(rows, h, forecasts.guess_mapping(rows[h])), "f.csv")
    with get_conn() as conn:
        saved = [dict(r) for r in conn.execute("SELECT * FROM forecasts")]
    hits = forecasts.posted_matches(saved)
    assert any(v["notice_id"] == opp["notice_id"] for v in hits.values())


def test_forecasts_page(loaded_db, it_naics):
    from tests.test_pages import assert_ok, run_page
    at = run_page("views/forecasts.py")
    assert_ok(at)
    assert any("Import a forecast spreadsheet" in e.label for e in at.expander)
    rows = make_rows(it_naics, "IT help desk support services")
    h = forecasts.header_row(rows)
    forecasts.save(forecasts.records(rows, h, forecasts.guess_mapping(rows[h])), "fy27.csv")
    at = run_page("views/forecasts.py")
    assert_ok(at)
    assert len(at.dataframe) >= 1
    assert any("Imported files (1)" in e.label for e in at.expander)
