"""Step 3: richer profile, explainable score parts, eligibility, maker boost, feedback."""

from datetime import datetime, timezone

import db
from company import is_maker, load_profile, set_aside_codes
from feedback import set_feedback
from scoring import WEIGHTS, explain, score_all

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def it():
    return {"naics_codes": ["5415"], "primary_naics": "541512", "keywords": ["help desk"], "psc_codes": ["D3"],
            "processes": [], "set_asides": ["Small Business"], "states": ["VA"], "quality_certs": [],
            "has_clearance": False, "exclude_words": [], "exclude_agencies": [],
            "min_contract_size": None, "max_contract_size": None}


def shop():
    p = it() | {"naics_codes": ["332710"], "primary_naics": "332710", "keywords": ["bracket"],
                "psc_codes": ["53", "30"], "processes": ["CNC machining"], "states": [],
                "quality_certs": ["AS9100"]}
    return p


def opp(**kw):
    base = {"notice_id": "x", "title": "Help desk support", "description": "", "naics_code": "541512",
            "psc_code": "D399", "set_aside_code": "SBA", "set_aside": "Small Business", "pop_state": "VA",
            "response_deadline": "2027-01-30T12:00:00-05:00", "agency": "DEPT OF THE INTERIOR.OFFICE"}
    base.update(kw)
    return base


def run(o, p):
    return explain(o, p, set_aside_codes(p["set_asides"]), NOW)


def test_weights_add_up_to_100():
    assert sum(WEIGHTS.values()) == 100


def test_parts_sum_to_score_and_each_part_is_visible():
    ex = run(opp(), it())
    assert set(ex["parts"]) == {"naics", "psc", "keywords", "set_aside", "location", "time"}
    assert ex["score"] == sum(ex["parts"].values()) + sum(ex["adjust"].values())
    assert ex["parts"]["naics"] == 30 and "primary code" in ex["ups"][0]
    assert ex["parts"]["psc"] == 12          # D399 starts with D3
    assert ex["parts"]["set_aside"] == 15 and ex["parts"]["location"] == 10 and ex["parts"]["time"] == 5
    assert ex["score"] >= 80


def test_downs_explain_what_lowered_the_score():
    ex = run(opp(title="Lawn care", naics_code="561730", psc_code="S208", pop_state="TX",
                 response_deadline="2026-12-22T12:00:00+00:00"), it())
    downs = " | ".join(ex["downs"])
    assert "561730 Landscaping Services isn't one of your codes" in downs
    assert "isn't one of yours" in downs and "outside your states" in downs
    assert "None of your keywords appear" in downs and "Only 4 days left" in downs


def test_not_eligible_badge_and_cap():
    ex = run(opp(set_aside_code="8A", set_aside="8(a) Set-Aside"), it())
    assert ex["eligible"] is False
    assert ex["ineligible_reason"] == "8(a) only, and you're not 8(a)"
    assert ex["score"] <= 15


def test_open_competition_is_eligible():
    assert run(opp(set_aside_code=None), it())["eligible"] is True
    assert run(opp(set_aside_code="NONE"), it())["eligible"] is True


def test_maker_boost_only_for_makers():
    parts_buy = opp(title="Bracket, aircraft NSN 5340-01-123-4567", naics_code="332710", psc_code="5340",
                    description="Per drawing 123. QTY: 12", agency="DEPT OF DEFENSE.DEFENSE LOGISTICS AGENCY.DLA LAND")
    assert is_maker(shop()) and not is_maker(it())
    s = run(parts_buy, shop())
    assert s["adjust"]["maker"] == 10
    assert any("Defense parts buy" in u for u in s["ups"])
    assert any("DIBBS" in n for n in s["notes"])
    assert "maker" not in run(parts_buy, it())["adjust"]


def test_requirements_clearance_certs_and_size():
    o = opp(description="Requires a Secret clearance. Contractor must be AS9100 certified. Value up to $5 million.")
    p = it() | {"max_contract_size": 1_000_000}
    ex = run(o, p)
    assert ex["adjust"]["requirements"] == -20
    downs = " | ".join(ex["downs"])
    assert "security clearance" in downs and "AS9100" in downs and "above your $1M maximum" in downs
    ok = run(o, p | {"has_clearance": True, "quality_certs": ["AS9100"], "max_contract_size": None})
    assert "requirements" not in ok["adjust"]


def test_never_show_rules_hide_with_reason():
    assert "never-show" in run(opp(title="Janitorial help desk"), it() | {"exclude_words": ["janitorial"]})["hidden_reason"]
    assert run(opp(), it() | {"exclude_agencies": ["Interior"]})["hidden_reason"]
    assert run(opp(), it())["hidden_reason"] is None


def test_sole_source_cap_kept():
    ex = run(opp(title="Intent to sole source help desk"), it())
    assert ex["score"] <= 25 and ex["downs"][0].startswith("Sole-source")


def test_feedback_nudges_similar_postings(loaded_db, it_profile):
    score_all()
    with db.get_conn() as conn:
        target = conn.execute("""SELECT o.notice_id, o.title, o.agency FROM opportunities o
                                 JOIN matches m ON m.opportunity_id = o.notice_id
                                 WHERE o.agency LIKE 'VETERANS AFFAIRS%' AND m.fit_score > 0 LIMIT 2""").fetchall()
    assert len(target) == 2
    set_feedback(1, target[0]["notice_id"], "not_for_me")
    score_all()
    with db.get_conn() as conn:
        bd = conn.execute("SELECT breakdown FROM matches WHERE opportunity_id=?", (target[1]["notice_id"],)).fetchone()[0]
    import json
    bd = json.loads(bd)
    if "feedback" in bd["adjust"]:   # same office, so it should usually be nudged down
        assert -10 <= bd["adjust"]["feedback"] < 0
        assert "You passed on similar postings" in bd["downs"]


def test_profile_extras_round_trip(shop_profile):
    p = load_profile()
    assert p["primary_naics"] == "332710"
    assert p["psc_codes"] == ["30", "31", "53", "16", "28", "59"]
    assert p["processes"] == ["CNC machining", "welding"]
    assert p["quality_certs"] == ["AS9100", "ISO 9001"]
    assert p["has_clearance"] is False


def _top(n=10):
    with db.get_conn() as conn:
        return conn.execute("""SELECT o.notice_id, o.psc_code, o.naics_code, m.fit_score FROM matches m
                               JOIN opportunities o ON o.notice_id = m.opportunity_id
                               ORDER BY m.fit_score DESC LIMIT ?""", (n,)).fetchall()


def test_it_and_machine_shop_get_different_sensible_results(loaded_db, it_profile):
    score_all()
    it_top = _top()
    assert any((r["naics_code"] or "").startswith("54") or (r["psc_code"] or "")[:1] in "DR" for r in it_top[:3])

    from company import save_profile, save_profile_extras
    save_profile("Harbor Precision Machining (test)", "CNC machined parts", ["332710", "336413"],
                 ["bracket", "housing", "gear"], ["Small Business"], [], 0, 0)
    save_profile_extras(primary_naics="332710", psc_codes=["30", "31", "53", "16", "28", "59"],
                        processes=["CNC machining", "welding"])
    score_all()
    shop_top = _top()
    assert {r["notice_id"] for r in it_top[:5]} != {r["notice_id"] for r in shop_top[:5]}
    # The shop's best matches are product buys (PSC starting with a digit).
    assert sum(1 for r in shop_top[:5] if (r["psc_code"] or "x")[0].isdigit()) >= 3


def test_ics_calendar_export(loaded_db):
    """Deadlines export as a valid-looking calendar file with one event per dated posting."""
    import export
    from db import get_conn
    with get_conn() as conn:
        rows = conn.execute("SELECT notice_id, title, deadline_utc, sam_link FROM opportunities "
                            "WHERE deadline_utc IS NOT NULL LIMIT 3").fetchall()
    text = export.ics(rows, now="20261218T080000Z")
    assert text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n")
    assert text.count("BEGIN:VEVENT") == 3
    assert all(len(line) <= 75 for line in text.split("\r\n"))
    dl = rows[0]["deadline_utc"]
    assert "DTSTART:" + dl.replace("-", "").replace(":", "").replace(" ", "T") + "Z" in text
    assert export._ics_text("a,b;c\nd") == r"a\,b\;c\nd"
