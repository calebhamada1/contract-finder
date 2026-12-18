"""Tests for turning SAM records into rows, saving them, and the database upgrade path."""

import json
import sqlite3

import db
from sam_pull import save_records, to_row
from tests.conftest import FIXTURES


def test_to_row_reads_the_main_fields(postings):
    rec = next(p for p in postings if (p.get("placeOfPerformance") or {}).get("state"))
    row = to_row(rec)
    assert row["notice_id"] == rec["noticeId"]
    assert row["title"] == rec["title"]
    assert row["agency"] == rec["fullParentPathName"]
    assert row["pop_state"] == rec["placeOfPerformance"]["state"].get("code") or rec["placeOfPerformance"]["state"]["name"]
    assert row["sam_link"].endswith(f"{rec['noticeId']}/view")
    assert json.loads(row["raw_json"]) == rec


def test_to_row_handles_missing_place_and_alt_setaside_names():
    row = to_row({"noticeId": "x1", "setAsideCode": "SBA", "setAside": "Small Business"})
    assert row["pop_state"] is None and row["pop_city"] is None
    assert row["set_aside_code"] == "SBA" and row["set_aside"] == "Small Business"


def test_to_row_state_name_fallback():
    row = to_row({"noticeId": "x2", "placeOfPerformance": {"state": {"name": "AL"}}})
    assert row["pop_state"] == "AL"


def test_save_records_counts_new_and_dedups(postings):
    with db.get_conn() as conn:
        assert save_records(conn, postings) == len(postings)
        assert save_records(conn, postings) == 0   # same notice IDs again: nothing new
        assert conn.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0] == len(postings)


def test_save_records_updates_changed_fields(postings):
    rec = dict(postings[0])
    with db.get_conn() as conn:
        save_records(conn, [rec])
        rec["title"] = "Changed title"
        save_records(conn, [rec])
        assert conn.execute("SELECT title FROM opportunities WHERE notice_id=?",
                            (rec["noticeId"],)).fetchone()[0] == "Changed title"


def test_save_records_skips_records_without_id():
    with db.get_conn() as conn:
        assert save_records(conn, [{"title": "no id"}]) == 0


def _v1_db(path):
    """A database built with the original v1 schema, with a few rows in it."""
    conn = sqlite3.connect(path)
    conn.executescript((FIXTURES / "schema_v1.sql").read_text(encoding="utf-8"))
    conn.execute("INSERT INTO companies (id, name, naics_codes) VALUES (1, 'Sample IT Co', '5415')")
    conn.execute("INSERT INTO opportunities (notice_id, title, solicitation_number) VALUES ('n1', 'T1', 'S1')")
    conn.execute("INSERT INTO matches (company_id, opportunity_id, fit_score, reasons) VALUES (1, 'n1', 55, '[]')")
    conn.execute("INSERT INTO pipeline (company_id, opportunity_id, status, notes) VALUES (1, 'n1', 'Bidding', 'hi')")
    conn.execute("INSERT INTO pull_log (posted_from, posted_to, fetched, new_records) VALUES ('2026-12-16', '2026-12-17', 1, 1)")
    conn.commit()
    conn.close()


def test_init_db_upgrades_v1_database_and_keeps_rows(tmp_path, monkeypatch):
    path = tmp_path / "v1.db"
    _v1_db(path)
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    db.init_db()  # running twice must be harmless
    with db.get_conn() as conn:
        assert conn.execute("SELECT name FROM companies WHERE id=1").fetchone()[0] == "Sample IT Co"
        assert conn.execute("SELECT title FROM opportunities").fetchone()[0] == "T1"
        assert conn.execute("SELECT fit_score FROM matches").fetchone()[0] == 55
        assert tuple(conn.execute("SELECT status, notes FROM pipeline").fetchone()) == ("Bidding", "hi")
        assert conn.execute("SELECT COUNT(*) FROM pull_log").fetchone()[0] == 1
