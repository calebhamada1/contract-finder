"""Tests for the fit score as it works in v1: each part, each cap, sole-source wording."""

from datetime import datetime, timezone

import pytest

from company import set_aside_codes
from scoring import (NOT_ELIGIBLE_CAP, SOLE_SOURCE_CAP, keyword_points, looks_sole_source,
                     naics_points, score_posting)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)

PROFILE = {"naics_codes": ["5415", "541519"], "keywords": ["help desk", "cybersecurity"],
           "set_asides": ["Service-Disabled Veteran-Owned (SDVOSB)"], "states": ["VA", "MD"]}
ELIGIBLE = set_aside_codes(PROFILE["set_asides"])


def opp(**kw):
    base = {"title": "Help desk support", "description": "", "naics_code": "541512",
            "set_aside_code": None, "set_aside": None, "pop_state": "VA",
            "response_deadline": "2027-01-30T12:00:00-05:00"}
    base.update(kw)
    return base


def test_naics_exact_prefix_and_related():
    assert naics_points("541519", ["541519"])[0] == 40
    assert naics_points("541512", ["5415"])[0] == 32
    assert naics_points("541690", ["541519"])[0] == 0     # 5416 vs 5415: different 4-digit
    assert naics_points("541511", ["541519"])[0] == 20     # same 4-digit group: related
    assert naics_points(None, ["5415"]) == (10, None)       # unknown: small neutral credit


def test_keywords_title_beats_description_and_caps_at_30():
    pts, hits = keyword_points("Help Desk", "", ["help desk"])
    assert pts == 15 and "title" in hits[0]
    pts, _ = keyword_points("", "cybersecurity work", ["cybersecurity"])
    assert pts == 8
    pts, _ = keyword_points("a b c", "", ["a", "b", "c"])
    assert pts == 30


def test_strong_match_scores_high():
    score, reasons = score_posting(opp(set_aside_code="SDVOSBC", set_aside="SDVOSB"), PROFILE, ELIGIBLE, NOW)
    assert score >= 70
    assert any("you qualify" in r for r in reasons)


def test_deadline_passed_is_zero():
    score, reasons = score_posting(opp(response_deadline="2026-12-01T12:00:00-05:00"), PROFILE, ELIGIBLE, NOW)
    assert score == 0 and reasons == ["Response deadline has passed"]


def test_ineligible_set_aside_caps_at_15():
    score, reasons = score_posting(opp(set_aside_code="8A", set_aside="8(a)"), PROFILE, ELIGIBLE, NOW)
    assert score <= NOT_ELIGIBLE_CAP
    assert "8(a) only, and you're not 8(a)" in reasons


def test_no_naics_or_keyword_fit_caps_at_20():
    score, _ = score_posting(opp(title="Grounds mowing", naics_code="561730"), PROFILE, ELIGIBLE, NOW)
    assert score <= 20


def test_sole_source_caps_at_25_with_warning():
    score, reasons = score_posting(opp(title="Intent to sole source help desk"), PROFILE, ELIGIBLE, NOW)
    assert score <= SOLE_SOURCE_CAP
    assert reasons[0].startswith("Sole-source")


@pytest.mark.parametrize("text", [
    "Notice of intent to sole source", "SOLE-SOURCE procurement", "single source award",
    "Intent to award to Acme", "only one responsible source", "Brand name justification",
])
def test_sole_source_patterns_match(text):
    assert looks_sole_source(text, None)


@pytest.mark.parametrize("text", [
    "This is not a sole source", "This is not sole source", "Open competition", None,
])
def test_sole_source_patterns_skip_negations(text):
    assert not looks_sole_source(text, None)


def test_location_outside_states_noted():
    _, reasons = score_posting(opp(pop_state="TX"), PROFILE, ELIGIBLE, NOW)
    assert any("outside your states" in r for r in reasons)


def test_deadline_soon_warning():
    _, reasons = score_posting(opp(response_deadline="2026-12-20T12:00:00+00:00"), PROFILE, ELIGIBLE, NOW)
    assert any("Deadline soon" in r for r in reasons)


def test_set_aside_eligibility_rules():
    assert {"SBA", "SBP", "SDVOSBC", "SDVOSBS"} <= set_aside_codes(["Service-Disabled Veteran-Owned (SDVOSB)"])
    edwosb = set_aside_codes(["Economically Disadvantaged Women-Owned (EDWOSB)"])
    assert {"WOSB", "EDWOSB", "SBA"} <= edwosb
    assert "8A" not in set_aside_codes(["HUBZone"])
    assert set_aside_codes([]) == set()
