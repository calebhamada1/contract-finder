"""AI briefs with a fake Anthropic client: parsing, caching, the spend cap, refusals.

No test here talks to the real Claude API.
"""

import json
from types import SimpleNamespace

import pytest

import ai_briefs
from db import get_conn
from scoring import score_all

GOOD_BRIEF = {
    "summary_lines": ["The Navy wants 40 machined brackets.", "Delivery to Norfolk, VA.", "Offers due in 3 weeks."],
    "facts": {"quantity": "40 each", "delivery_date": "90 days after award", "place": "Norfolk, VA",
              "estimated_value": "", "contact": "Pat Doe, pat@example.mil", "question_deadline": ""},
    "bid": {"recommendation": "Bid", "confidence": "Medium",
            "reasons": [{"factor": "fit", "rating": "Good", "note": "Matches CNC work."},
                        {"factor": "time", "rating": "Concern", "note": "Short lead time."},
                        {"factor": "fit", "rating": "Concern", "note": "duplicate should be dropped"}]},
}
GOOD_CHECKLIST = {"items": [
    {"category": "submission", "item": "Email the quote to the buyer", "due": ""},
    {"category": "deadline", "item": "Offers due", "due": "2027-01-10 2:00 PM ET"},
    {"category": "deadline", "item": "offers due", "due": ""},   # duplicate, dropped
]}


class FakeMessages:
    def __init__(self, client):
        self.client = client

    def create(self, **kwargs):
        self.client.calls.append(kwargs)
        kind = "brief" if kwargs["system"] == ai_briefs.BRIEF_SYSTEM else "checklist"
        stop = self.client.stop_reason
        payload = self.client.payloads.get(kind, GOOD_BRIEF if kind == "brief" else GOOD_CHECKLIST)
        text = payload if isinstance(payload, str) else json.dumps(payload)
        return SimpleNamespace(
            stop_reason=stop, model=kwargs["model"],
            content=[SimpleNamespace(type="text", text="" if stop == "refusal" else text)],
            usage=SimpleNamespace(input_tokens=2000, output_tokens=400),
        )


class FakeClient:
    def __init__(self, stop_reason="end_turn", payloads=None):
        self.calls = []
        self.stop_reason = stop_reason
        self.payloads = payloads or {}
        self.messages = FakeMessages(self)
        self.beta = SimpleNamespace(messages=self.messages)


@pytest.fixture
def scored(loaded_db, shop_profile):
    score_all()
    return loaded_db


def _count(table="ai_results"):
    with get_conn() as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_parse_brief_tidies_answer():
    out = ai_briefs.parse_brief(GOOD_BRIEF)
    assert out["bid"]["recommendation"] == "Bid"
    factors = [r["factor"] for r in out["bid"]["reasons"]]
    assert factors == ai_briefs.FACTORS               # every factor, once, in checklist order
    assert out["bid"]["reasons"][0]["note"] == "Matches CNC work."   # first one wins
    assert out["bid"]["reasons"][1]["rating"] == "Neutral"           # missing factor filled in
    assert out["facts"]["quantity"] == "40 each"


def test_parse_brief_rejects_broken_answer():
    with pytest.raises(ai_briefs.BadAnswer):
        ai_briefs.parse_brief({"summary_lines": [], "facts": {}, "bid": {"recommendation": "Bid",
                                                                         "confidence": "Low", "reasons": []}})
    with pytest.raises(ai_briefs.BadAnswer):
        ai_briefs.parse_brief({"facts": {}})


def test_parse_checklist_dedupes_and_keys():
    out = ai_briefs.parse_checklist(GOOD_CHECKLIST)
    assert [i["item"] for i in out["items"]] == ["Email the quote to the buyer", "Offers due"]
    assert all(len(i["key"]) == 12 for i in out["items"])


def test_run_saves_results_and_second_run_makes_no_calls(scored):
    client = FakeClient()
    stats = ai_briefs.run(limit=5, cap=2.0, client=client)
    assert stats.briefed == 5
    first_calls = len(client.calls)
    assert first_calls >= 5
    assert stats.spent > 0
    # Haiku calls never carry the fallback parameter or beta header.
    for call in client.calls:
        assert call["model"] == "claude-haiku-5-5"
        assert "fallbacks" not in call and "betas" not in call
        assert call["output_config"]["effort"] == "low"
        assert call["output_config"]["format"]["type"] == "json_schema"

    again = FakeClient()
    stats2 = ai_briefs.run(limit=5, cap=2.0, client=again)
    assert again.calls == []
    assert stats2.briefed == 0 and stats2.cached >= 5


def test_checklist_only_when_description_saved(scored, descriptions):
    client = FakeClient()
    with get_conn() as conn:
        no_desc = conn.execute("SELECT notice_id FROM opportunities WHERE description IS NULL LIMIT 1").fetchone()[0]
    with_desc = next(iter(descriptions))
    ai_briefs.run(client=client, notice_ids=[no_desc, with_desc], cap=2.0)
    with get_conn() as conn:
        kinds = {(r[0], r[1]) for r in conn.execute("SELECT notice_id, kind FROM ai_results")}
    assert (no_desc, "brief") in kinds and (no_desc, "checklist") not in kinds
    assert (with_desc, "checklist") in kinds


def test_cap_stops_calls(scored):
    client = FakeClient()
    cap = 0.004   # each fake call really costs $0.0004, but the worst case is checked first
    stats = ai_briefs.run(limit=40, cap=cap, client=client, kinds=("brief",))
    assert stats.stopped_by_cap
    assert 1 <= len(client.calls) < 40
    assert stats.spent <= cap
    # The next call's worst case would have gone over the cap.
    assert stats.spent + ai_briefs.worst_case_cost("claude-haiku-5-5", "x" * 1000, "brief") > cap


def test_zero_cap_makes_no_calls(scored):
    client = FakeClient()
    stats = ai_briefs.run(limit=5, cap=0, client=client)
    assert client.calls == [] and stats.stopped_by_cap


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_refusal_and_cutoff_save_nothing(scored, stop):
    client = FakeClient(stop_reason=stop)
    stats = ai_briefs.run(limit=3, cap=2.0, client=client, kinds=("brief",))
    assert _count() == 0
    assert (stats.refused if stop == "refusal" else stats.cut_off) == 3
    assert stats.spent > 0   # declined calls still cost something, and that's counted


def test_bad_json_saves_nothing(scored):
    client = FakeClient(payloads={"brief": "not json"})
    stats = ai_briefs.run(limit=2, cap=2.0, client=client, kinds=("brief",))
    assert _count() == 0 and len(stats.errors) == 2


def test_api_error_stops_run_with_friendly_message(scored):
    from ai import SummaryError

    class Broken(FakeClient):
        def __init__(self):
            super().__init__()
            self.messages = SimpleNamespace(create=self._boom)

        def _boom(self, **kw):
            raise SummaryError("Your Claude API account is out of credits.")

    stats = ai_briefs.run(limit=5, cap=2.0, client=Broken())
    assert stats.errors == ["Your Claude API account is out of credits."]
    assert _count() == 0


def test_non_haiku_model_uses_fallback(scored, monkeypatch):
    monkeypatch.setenv("AI_MODEL", "claude-sonnet-5-5")
    client = FakeClient()
    ai_briefs.run(limit=1, cap=2.0, client=client, kinds=("brief",))
    assert client.calls[0]["fallbacks"] == "default"
    with get_conn() as conn:
        assert conn.execute("SELECT model FROM ai_results").fetchone()[0] == "claude-sonnet-5-5"


def test_latest_recommendations_ticks_and_spend(scored):
    client = FakeClient()
    ai_briefs.run(limit=2, cap=2.0, client=client)
    with get_conn() as conn:
        nid = conn.execute("SELECT notice_id FROM ai_results WHERE kind='brief' LIMIT 1").fetchone()[0]
    brief = ai_briefs.latest(nid, "brief", 1)
    assert brief["bid"]["recommendation"] == "Bid" and brief["_model"] == "claude-haiku-5-5"
    assert ai_briefs.recommendations([nid], 1) == {nid: "Bid"}
    ai_briefs.set_tick(1, nid, "abc", True)
    assert ai_briefs.ticks(1, nid) == {"abc"}
    ai_briefs.set_tick(1, nid, "abc", False)
    assert ai_briefs.ticks(1, nid) == set()
    s = ai_briefs.spend_summary()
    assert s["total_results"] >= 2 and s["total_usd"] > 0


def test_spend_cap_setting(monkeypatch):
    monkeypatch.setenv("AI_SPEND_CAP_USD", "0.50")
    assert ai_briefs.spend_cap() == 0.5
    monkeypatch.setenv("AI_SPEND_CAP_USD", "lots")
    assert ai_briefs.spend_cap() == ai_briefs.DEFAULT_CAP_USD
