"""Step 2: notice types, closed postings, SAM call guard, pull log, code names, cleaning."""

import io
import urllib.request

import pytest

import clean
import codes
import db
import sam_pull
from queries import list_filters
from sam_pull import SamError, save_records


# ---- Notice types -------------------------------------------------------------
def test_every_sam_type_has_a_plain_label():
    for sam_type in codes.PTYPES.values():
        assert codes.notice_label(sam_type) and codes.notice_help(sam_type)
    assert codes.notice_label("Sources Sought") == "Market research"
    assert codes.notice_label(None) == "Posting"
    assert codes.notice_label("Something New") == "Something New"   # unknown types shown as-is


def test_pull_asks_for_award_and_justification():
    assert {"a", "u"} <= set(sam_pull.ALL_TYPES)


def test_award_and_justification_never_scored(loaded_db, it_profile):
    from scoring import score_all
    score_all()
    with db.get_conn() as conn:
        scored_types = {r[0] for r in conn.execute(
            "SELECT o.notice_type FROM matches m JOIN opportunities o ON o.notice_id = m.opportunity_id")}
    assert "Award Notice" not in scored_types and "Justification" not in scored_types
    assert "Solicitation" in scored_types


# ---- Closed postings ------------------------------------------------------------
def test_closed_postings_hidden_by_default():
    recs = [{"noticeId": "open1", "responseDeadLine": "2099-01-01T00:00:00-05:00", "active": "Yes"},
            {"noticeId": "past1", "responseDeadLine": "2020-01-01T00:00:00-05:00", "active": "Yes"},
            {"noticeId": "inact", "responseDeadLine": "2099-01-01T00:00:00-05:00", "active": "No"},
            {"noticeId": "nodl", "active": "Yes"}]
    with db.get_conn() as conn:
        save_records(conn, recs)
        shown = {r[0] for r in conn.execute("SELECT notice_id FROM opportunities o WHERE 1=1" + list_filters())}
        everything = {r[0] for r in conn.execute(
            "SELECT notice_id FROM opportunities o WHERE 1=1" + list_filters(show_closed=True))}
    assert shown == {"open1", "nodl"}
    assert everything == {"open1", "past1", "inact", "nodl"}


# ---- SAM call guard -----------------------------------------------------------
class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_call_guard_stops_at_limit(monkeypatch):
    monkeypatch.setenv("SAM_DAILY_CALL_LIMIT", "2")
    calls = []
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=0: calls.append(req.full_url) or FakeResponse(b"{}"))
    sam_pull.http_get("https://example.test/x", {})
    sam_pull.http_get("https://example.test/x", {})
    with pytest.raises(SamError, match="limit"):
        sam_pull.http_get("https://example.test/x", {})
    assert len(calls) == 2
    assert sam_pull.calls_today() == 2


def test_failed_pull_is_logged_with_error(monkeypatch):
    def boom(*a, **k):
        raise SamError("SAM.gov took too long to answer.")
    monkeypatch.setattr(sam_pull, "fetch_page", boom)
    with pytest.raises(SamError):
        sam_pull.pull(days=1)
    with db.get_conn() as conn:
        row = conn.execute("SELECT fetched, errors FROM pull_log").fetchone()
    assert row["fetched"] is None and "too long" in row["errors"]


def test_pull_logs_new_and_updated(monkeypatch, postings):
    pages = [{"totalRecords": 3, "opportunitiesData": postings[:3]}]
    monkeypatch.setattr(sam_pull, "fetch_page", lambda *a: pages[0])
    sam_pull.pull(days=1)
    changed = [dict(p) for p in postings[:3]]
    changed[0]["title"] = "New title"
    pages[0] = {"totalRecords": 3, "opportunitiesData": changed}
    stats = sam_pull.pull(days=1)
    assert stats["new"] == 0 and stats["updated"] == 1
    with db.get_conn() as conn:
        rows = conn.execute("SELECT new_records, updated_records, errors FROM pull_log ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [(3, 0, None), (0, 1, None)]


# ---- Code names --------------------------------------------------------------
def test_code_names_from_data_files():
    assert codes.naics_name("332710") == "Machine Shops"
    assert codes.naics_label("541512") == "541512 Computer Systems Design Services"
    assert codes.psc_name("1005") == "Guns, Through 30Mm"
    assert codes.set_aside_name("SBA") == "Small Business Set Aside - Total"


def test_unknown_codes_show_code_alone():
    assert codes.naics_name("999999") is None
    assert codes.naics_label("999999") == "999999"
    assert codes.psc_label("ZZZZ") == "ZZZZ"
    assert codes.naics_label(None) == ""


def test_search_codes_by_name():
    hits = codes.search_codes(codes.all_naics(), "machine")
    assert "332710" in hits
    assert codes.search_codes(codes.all_naics(), "3327")[0].startswith("3327")
    assert codes.search_codes(codes.all_naics(), "  ") == []


# ---- Cleaning -----------------------------------------------------------------
def test_agency_names():
    assert clean.agency_name("VETERANS AFFAIRS, DEPARTMENT OF") == "Department of Veterans Affairs"
    assert clean.agency_name("DEPT OF THE NAVY") == "Department of the Navy"
    assert clean.agency_name("") == ""


def test_nice_case_and_department_name_unchanged():
    # Same output as before the move out of ui.py / market.py.
    assert clean.nice_case("DEPT OF THE NAVY") == "Dept of the Navy"
    assert clean.department_name("Veterans Affairs, Department of") == "Department of Veterans Affairs"
    assert clean.department_name("Interior, Department of the") == "Department of the Interior"
    import ui
    assert ui.nice_case is clean.nice_case


def test_state_codes():
    assert clean.state_code("Virginia") == "VA"
    assert clean.state_code(" va ") == "VA"
    assert clean.state_code("Atlantis") is None
    assert clean.state_code(None) is None


def test_dollar_amounts_and_money():
    assert clean.dollar_amounts("Up to $1.2M, min $500,000 and $5 million; $250K") == [1.2e6, 5e5, 5e6, 2.5e5]
    assert clean.dollar_amounts("no money here") == []
    assert clean.money(1_234_567) == "$1.2M"
    assert clean.money(45_000) == "$45K"
    assert clean.money(950) == "$950"
    assert clean.money(None) == ""


def test_tidy_title_fixes_all_caps_only():
    assert clean.tidy_title("JANITORIAL SERVICES FOR THE VA CLINIC") == "Janitorial Services for the VA Clinic"
    assert clean.tidy_title("Help desk for iPhone users") == "Help desk for iPhone users"


def test_users_table_exists():
    with db.get_conn() as conn:
        assert {"id", "company_id", "name", "email", "created_at"} <= db.columns(conn, "users")
