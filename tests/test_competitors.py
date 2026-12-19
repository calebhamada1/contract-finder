"""Who you're up against: incumbent, competitors and company profiles, with USAspending faked (no real calls)."""

from datetime import date, timedelta

import pytest

import awards
import competitors as c
from db import get_conn

TODAY = date.today()
VA_AGENCY = "VETERANS AFFAIRS, DEPARTMENT OF.VETERANS AFFAIRS, DEPARTMENT OF.246-NETWORK CONTRACT OFFICE 6 (36C246)"


def opp(**kw):
    base = {"notice_id": "n1", "naics_code": "561720", "psc_code": "S201", "agency": VA_AGENCY,
            "title": "Janitorial Services Salem VA Medical Center", "pop_state": "VA",
            "solicitation_number": "36C24625Q0001"}
    return base | kw


def award(i, winner="Acme Cleaning LLC", amount=500_000, desc="JANITORIAL SERVICES SALEM VAMC", state="VA",
          end_days=200, naics="561720", agency="Department of Veterans Affairs",
          office="Veterans Health Administration"):
    return {"Award ID": f"36C24621C{i:04d}", "Recipient Name": winner, "Award Amount": amount,
            "Start Date": "2021-10-01", "End Date": (TODAY + timedelta(days=end_days)).isoformat(),
            "Awarding Agency": agency, "Awarding Sub Agency": office, "Description": desc,
            "NAICS": {"code": naics, "description": "JANITORIAL SERVICES"}, "generated_internal_id": f"CONT_AWD_{i}",
            "recipient_id": f"rid-{winner[:4]}", "Recipient UEI": "UEI123", "Place of Performance State Code": state}


@pytest.fixture
def fake(monkeypatch):
    """Answers by what was asked: exact contract numbers, company search, market, or similar contracts."""
    calls = []
    answers = {"similar": [award(1), award(2, "Bright Floors Inc", 900_000, "FLOOR CARE TOLEDO", "OH", 400),
                           award(3, "Acme Cleaning LLC", 300_000, "JANITORIAL ROANOKE CLINIC", "VA", 900),
                           award(4, "Zeta Services", 1_200_000, "GROUNDS MAINTENANCE", "VA", -900)],
               "named": [], "company": [award(9, end_days=100), award(10, amount=2_000_000, naics="541511", end_days=800,
                                                                    agency="Department of Defense")],
               "market": [{"name": "TOP CLEANERS LLC", "amount": 9_000_000, "recipient_id": "r1", "uei": "U1"},
                          {"name": "SECOND INC", "amount": 4_000_000, "recipient_id": None, "uei": "U2"}]}

    def post(url, body):
        f = body.get("filters", {})
        kind = ("market" if url == c.CATEGORY_API else "named" if "award_ids" in f
                else "company" if "recipient_search_text" in f else "similar")
        calls.append((kind, body))
        return {"results": answers[kind]}

    monkeypatch.setattr(awards, "_post", post)
    return calls, answers


# ---------- pure helpers ----------

def test_keywords_skip_filler_words():
    assert c.keywords("Janitorial Services Salem VA Medical Center") == ["janitorial", "medical", "salem"]
    assert c.keywords("Sources Sought: Notice of Intent - Services") == []


def test_company_key_groups_name_variants():
    assert c.company_key("ACME CORP., INC.") == c.company_key("Acme Corp") == "acme"
    assert c.company_key("The Smith & Jones Company, LLC") == "smith & jones"


def test_contract_numbers_need_letters_digits_and_length():
    s = "The current contract W912DY-20-C-0001 (NAICS 561720, phone 555-123-4567) ends 09/30/2026."
    assert c.contract_numbers(s) == ["W912DY20C0001"]
    assert c.contract_numbers("Under 36C24620D0045 and 36C24620D0045.") == ["36C24620D0045"]
    assert c.contract_numbers("Solicitation 36C24625Q0001", exclude={"36C24625Q0001"}) == []


def test_text_mentions_find_incumbent_sentences():
    texts = {"Description": "Provide cleaning. The incumbent contractor is Acme Cleaning LLC under contract "
                            "36C24620D0045. Offers are due soon.",
             "SOW.pdf": "Nothing here. This work is currently performed by Bright Floors Inc."}
    found = c.text_mentions(texts, "36C24625Q0001")
    assert [m["source"] for m in found] == ["Description", "SOW.pdf"]
    assert found[0]["contract_ids"] == ["36C24620D0045"] and "Acme" in found[0]["quote"]
    assert found[1]["contract_ids"] == []


def test_size_stats():
    assert c.size_stats([1, 2]) is None
    s = c.size_stats([100, 200, 300, 400, 500])
    assert s["median"] == 300 and s["low"] == 200 and s["high"] == 400 and s["n"] == 5


def test_incumbent_score_rewards_matching_place_and_title():
    o = opp()
    same, why = c.incumbent_score(c._award(award(1)), o, c.keywords(o["title"]), TODAY)
    other, _ = c.incumbent_score(c._award(award(2, desc="JANITORIAL SALEM", state="OH")), o, [], TODAY)
    stale, _ = c.incumbent_score(c._award(award(3, end_days=-900)), o, [], TODAY)
    assert same > other and same > stale
    assert any("same state" in w for w in why)


def test_similar_query_uses_state_only_for_on_site_work():
    assert c.similar_query(opp())["state"] == "VA"
    assert c.similar_query(opp(naics_code="332710"))["state"] is None       # machined parts ship anywhere
    body = c.similar_body(c.similar_query(opp()), today=date(2026, 12, 18))
    f = body["filters"]
    assert f["keywords"] == ["janitorial", "medical", "salem"]
    assert f["place_of_performance_locations"] == [{"country": "USA", "state": "VA"}]
    assert f["time_period"][0]["start_date"] == "2024-12-18"


# ---------- lookups (faked) ----------

def test_for_posting_finds_likely_incumbent_and_caches(fake):
    calls, _ = fake
    s = c.for_posting(opp(), texts={"Description": "Clean the building."})
    inc = c.likely_incumbent(s)
    assert inc["winner"] == "Acme Cleaning LLC" and inc["confidence"] in ("Likely", "Possible")
    assert s["winners"][0]["name"] == "Zeta Services" or s["winners"][0]["total"] >= s["winners"][1]["total"]
    assert s["size"]["n"] == 4 and s["mentions"] == [] and s["named"] == []
    assert [k for k, _ in calls] == ["similar"]
    c.for_posting(opp(), texts={})
    assert len(calls) == 1                                  # saved for a week
    assert c.cached_for_posting(opp())["count"] == 4
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM api_calls WHERE kind='competition'").fetchone()[0] == 1


def test_contract_number_in_posting_is_looked_up_exactly(fake):
    calls, answers = fake
    answers["named"] = [award(7, "Named Holder Inc")]
    s = c.for_posting(opp(), texts={"Description": "The incumbent holds contract 36C24620D0045."})
    assert c.likely_incumbent(s)["winner"] == "Named Holder Inc"
    assert c.likely_incumbent(s)["confidence"] == "Named in the posting"
    named_call = next(b for k, b in calls if k == "named")
    assert named_call["filters"]["award_ids"] == ["36C24620D0045"]


def test_unknown_contract_number_tries_idvs_then_gives_up(fake):
    calls, _ = fake
    s = c.for_posting(opp(), texts={"Description": "Current contract 36C24620D0045 ends soon."})
    named = [b for k, b in calls if k == "named"]
    assert len(named) == 2 and named[1]["filters"]["award_type_codes"] == c.IDV_TYPES
    assert s["named"] == [] and s["mentions"]


def test_few_results_in_state_widen_to_country(fake):
    calls, answers = fake
    answers["similar"] = [award(1)]
    c.for_posting(opp(), texts={})
    bodies = [b for k, b in calls if k == "similar"]
    assert len(bodies) == 2
    assert "place_of_performance_locations" in bodies[0]["filters"]
    assert "place_of_performance_locations" not in bodies[1]["filters"]
    assert c.cached_for_posting(opp()) is not None


def test_posting_without_codes_has_no_competition(fake):
    assert c.for_posting(opp(naics_code="", psc_code=""), texts={}) is None


def test_market_small_and_all_are_separate(fake, it_profile):
    from company import load_profile
    calls, _ = fake
    p = load_profile()
    m = c.market(p)
    assert m["companies"][0]["name"] == "TOP CLEANERS LLC" and m["companies"][0]["link"].endswith("r1/latest")
    assert calls[0][1]["filters"]["recipient_type_names"] == ["small_business"]
    c.market(p, small_only=False)
    assert "recipient_type_names" not in calls[1][1]["filters"]
    c.market(p)
    assert len(calls) == 2
    assert c.cached_market(p)["small_only"] is True


def test_company_profile(fake):
    s = c.company("acme cleaning", {"naics_codes": ["5617"]})
    assert s["count"] == 2 and s["total"] == 2_500_000
    assert s["in_your_codes"] == {"count": 1, "total": 500_000}
    assert s["agencies"][0]["agency"] == "Department of Defense"
    assert len(s["ending_soon"]) == 1 and s["link"].endswith("/latest")
    assert c.cached_company("Acme Cleaning", {"naics_codes": ["5617"]})["count"] == 2
    with pytest.raises(c.CompetitorError):
        c.company("ab")


def test_daily_limit_applies(fake, monkeypatch):
    monkeypatch.setenv("USASPENDING_DAILY_CALL_LIMIT", "0")
    with pytest.raises(awards.AwardsError):
        c.company("Acme Cleaning")


# ---------- screens ----------

def test_competition_tab_on_posting_page(loaded_db, it_profile, fake):
    from scoring import score_all
    from tests.test_pages import assert_ok, run_page
    calls, _ = fake
    score_all()
    with get_conn() as conn:
        nid = conn.execute("SELECT notice_id FROM opportunities WHERE naics_code IS NOT NULL LIMIT 1").fetchone()[0]
    at = run_page("views/detail.py", {"id": nid})
    assert_ok(at)
    next(b for b in at.button if b.label == "Look up the competition").click().run()
    assert_ok(at)
    assert calls and calls[0][0] == "similar"
    text = " ".join(m.value for m in at.markdown)
    assert "Likely incumbent" in text and "Who wins contracts like this" in text


def test_competitors_page_market_and_profile(loaded_db, it_profile, fake):
    from tests.test_pages import assert_ok, run_page
    calls, _ = fake
    at = run_page("views/competitors.py")
    assert_ok(at)
    next(b for b in at.button if b.label == "Look them up").click().run()
    assert_ok(at)
    assert [k for k, _ in calls] == ["market"]
    at = run_page("views/competitors.py", {"name": "Acme Cleaning LLC"})
    assert_ok(at)
    next(b for b in at.button if b.label == "Look them up" and b.key == "company_btn").click().run()
    assert_ok(at)
    assert "company" in [k for k, _ in calls]
    assert "Where they win" in " ".join(m.value for m in at.markdown)
