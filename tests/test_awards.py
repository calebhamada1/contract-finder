"""Award history from USAspending, with the API replaced by a saved answer (no real calls)."""

import json

import pytest

import awards
from tests.conftest import FIXTURES

RAW = json.loads((FIXTURES / "awards_541511_va.json").read_text(encoding="utf-8"))


def opp(naics="541511", psc="DA01", agency="VETERANS AFFAIRS, DEPARTMENT OF.VETERANS AFFAIRS, DEPARTMENT OF.236-ANN ARBOR"):
    return {"naics_code": naics, "psc_code": psc, "agency": agency}


@pytest.fixture
def fake_api(monkeypatch):
    calls = []

    def post(url, body):
        calls.append(body)
        return RAW
    monkeypatch.setattr(awards, "_post", post)
    return calls


def test_agency_names_map_to_usaspending():
    assert awards.usaspending_agency("DEPT OF DEFENSE.DEPT OF THE NAVY") == "Department of Defense"
    assert awards.usaspending_agency("VETERANS AFFAIRS, DEPARTMENT OF") == "Department of Veterans Affairs"
    assert awards.usaspending_agency("INTERIOR, DEPARTMENT OF THE.NATIONAL PARK SERVICE") == "Department of the Interior"
    assert awards.usaspending_agency("GENERAL SERVICES ADMINISTRATION") == "General Services Administration"
    assert awards.usaspending_agency("SOME MADE UP OFFICE") is None
    assert awards.usaspending_agency(None) is None


def test_query_prefers_naics_and_falls_back_to_psc():
    assert awards.query_for(opp()) == {"naics": "541511", "psc": None, "agency": "Department of Veterans Affairs"}
    assert awards.query_for(opp(naics=None))["psc"] == "DA01"
    assert awards.query_for(opp(naics="", psc="")) is None


def test_request_body_filters():
    from datetime import date
    body = awards.request_body(awards.query_for(opp()), today=date(2026, 12, 18))
    f = body["filters"]
    assert f["naics_codes"] == {"require": ["541511"]}
    assert f["agencies"][0]["name"] == "Department of Veterans Affairs"
    assert f["time_period"] == [{"start_date": "2023-12-18", "end_date": "2026-12-18"}]
    assert body["limit"] == 100 and body["sort"] == "Award Amount"


def test_summarize_fixture():
    s = awards.summarize(RAW)
    assert s["count"] > 50 and s["more"] is True
    assert s["winners"][0]["total"] >= s["winners"][1]["total"]
    assert s["signal"] in awards.SIGNALS
    assert s["top_awards"][0]["link"].startswith("https://www.usaspending.gov/award/")


@pytest.mark.parametrize("results,more,signal", [
    ([], False, "none"),
    ([("A", 100), ("A", 50)], False, "dominated"),
    ([("A", 60), ("B", 30), ("C", 20)], False, "dominated"),
    ([("A", 30), ("B", 30), ("C", 20)], False, "few"),
    ([(chr(65 + i), 10) for i in range(10)], False, "open"),
    ([("A", 30), ("B", 30), ("C", 20)], True, "open"),
])
def test_competition_signal(results, more, signal):
    raw = {"results": [{"Recipient Name": n, "Award Amount": a, "Award ID": str(i)} for i, (n, a) in enumerate(results)],
           "page_metadata": {"hasNext": more}}
    assert awards.summarize(raw)["signal"] == signal


def test_lookup_caches_and_counts_calls(fake_api):
    first = awards.lookup(opp())
    assert len(fake_api) == 1 and first["count"] > 0
    again = awards.lookup(opp())
    assert len(fake_api) == 1          # second time comes from the cache
    assert again["winners"] == first["winners"]
    assert awards.calls_today() == 1
    awards.lookup(opp(), force=True)
    assert len(fake_api) == 2


def test_daily_limit_stops_calls(fake_api, monkeypatch):
    monkeypatch.setenv("USASPENDING_DAILY_CALL_LIMIT", "1")
    awards.lookup(opp())
    with pytest.raises(awards.AwardsError, match="limit"):
        awards.lookup(opp(naics="541512"))
    assert len(fake_api) == 1


def test_network_error_is_friendly(monkeypatch):
    import urllib.error

    def boom(url, body):
        raise urllib.error.URLError("no network")
    monkeypatch.setattr(awards, "_post", boom)
    with pytest.raises(awards.AwardsError, match="Couldn't reach"):
        awards.lookup(opp())


def test_prefetch_skips_cached_and_duplicates(fake_api):
    rows = [opp(), opp(), opp(naics="541512")]
    out = awards.prefetch(rows, limit=5)
    assert out["looked_up"] == 2 and len(fake_api) == 2
    out = awards.prefetch(rows, limit=5)
    assert out["looked_up"] == 0 and out["already_saved"] == 2


def test_award_tab_on_posting_page(loaded_db, it_profile, fake_api):
    from scoring import score_all
    from tests.test_pages import assert_ok, run_page
    import db
    score_all()
    with db.get_conn() as conn:
        nid = conn.execute("SELECT notice_id FROM opportunities WHERE naics_code IS NOT NULL LIMIT 1").fetchone()[0]
    at = run_page("views/detail.py", {"id": nid})
    assert_ok(at)
    btn = next(b for b in at.button if b.label == "Look up past awards")
    btn.click().run()
    assert_ok(at)
    assert len(fake_api) == 1
    text = " ".join(m.value for m in at.markdown)
    assert "Top winners" in text and "USAspending.gov" in " ".join(c.value for c in at.caption)
