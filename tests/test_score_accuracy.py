"""Score accuracy on a small hand-labeled set (tests/fixtures/fit_labels.json).

Each label says whether a posting is a good or bad fit for one of the made-up test companies.
'good' should score 40 or more ("worth a look"); 'bad' should score under 30. The test fails if
fewer than 90% agree, and prints every disagreement so a change to the scoring can be judged.
"""

import json
from datetime import datetime, timezone

import pytest

from company import load_profile, save_profile, save_profile_extras, set_aside_codes
from db import get_conn
from scoring import explain
from tests.conftest import FIXTURES

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
LABELS = json.loads((FIXTURES / "fit_labels.json").read_text(encoding="utf-8"))
GOOD_MIN, BAD_MAX, MIN_AGREEMENT = 40, 30, 0.9


def make_profile(which: str) -> dict:
    if which == "shop":
        save_profile("Harbor Precision Machining (test)", "CNC machined parts for aerospace and defense",
                     ["332710", "332721", "336413"], ["machined parts", "bushing", "bracket", "housing", "gear"],
                     ["Small Business"], [], 0, 0)
        save_profile_extras(primary_naics="332710", psc_codes=["30", "31", "53", "16", "28", "59"],
                            processes=["CNC machining", "welding"], quality_certs=["AS9100", "ISO 9001"])
    else:
        save_profile("Bluefin Network Services (test)", "IT help desk and cybersecurity",
                     ["5415", "541519", "518210"], ["help desk", "cybersecurity", "software", "network"],
                     ["Service-Disabled Veteran-Owned (SDVOSB)"], ["VA", "MD", "DC"], 0, 0)
        save_profile_extras(primary_naics="541519")
    return load_profile()


@pytest.mark.parametrize("which", ["shop", "it"])
def test_scores_agree_with_hand_labels(loaded_db, which):
    profile = make_profile(which)
    codes = set_aside_codes(profile["set_asides"])
    with get_conn() as conn:
        rows = {r["notice_id"][:10]: dict(r) for r in conn.execute("SELECT * FROM opportunities")}
    agree, misses = 0, []
    for label, items in LABELS[which].items():
        for short_id, why in items.items():
            score = explain(rows[short_id], profile, codes, NOW)["score"]
            ok = score >= GOOD_MIN if label == "good" else score < BAD_MAX
            agree += ok
            if not ok:
                misses.append(f"{short_id} labeled {label} ({why}) but scored {score}")
    total = sum(len(v) for v in LABELS[which].values())
    print(f"\n{which}: {agree}/{total} agree" + "".join(f"\n  miss: {m}" for m in misses))
    assert agree / total >= MIN_AGREEMENT, misses
