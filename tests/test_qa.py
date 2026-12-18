"""Ask a posting: answers come only from saved text, quotes are checked, nothing saved on refusals.

The Claude client is faked; nothing here calls the real API.
"""

import json
from types import SimpleNamespace

import pytest

import attachments
import qa
from db import get_conn
from tests.test_attachments import files, posting  # noqa: F401  (fixtures)


class FakeQA:
    def __init__(self, payload=None, stop_reason="end_turn"):
        self.calls = []
        self.payload = payload
        self.stop_reason = stop_reason
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=self.messages)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        text = self.payload if isinstance(self.payload, str) else json.dumps(self.payload)
        return SimpleNamespace(stop_reason=self.stop_reason,
                               content=[SimpleNamespace(type="text", text=text)],
                               usage=SimpleNamespace(input_tokens=9000, output_tokens=300))


ANSWER = {"answer": "Yes. You need AS9100 certification.", "found": True, "quotes": [
    {"source": "Statement of Work.pdf", "quote": "Contractor shall hold AS9100 certification."},
    {"source": "Statement of Work.pdf", "quote": "Contractor shall hold a Top Secret clearance."},   # made up
]}


def test_quotes_are_checked_against_the_text():
    texts = {"Description": "Offers are due January 10.", "SOW.pdf": "The contractor shall\nprovide 40\u2013 50 units."}
    out = qa.check_quotes([
        {"source": "SOW.pdf", "quote": "the Contractor shall provide 40- 50 units."},   # spacing, case, dash
        {"source": "SOW.pdf", "quote": "Offers are due January 10"},                    # wrong source named
        {"source": "Description", "quote": "Offers are due March 3."},                  # not in the text
        {"source": "x", "quote": ""},                                                   # empty, dropped
    ], texts)
    assert [q["verified"] for q in out] == [True, True, False]
    assert out[1]["source"] == "Description"


def test_ask_uses_attachments_and_saves(posting, files, monkeypatch):  # noqa: F811
    attachments.fetch(posting)
    client = FakeQA(ANSWER)
    out = qa.ask(posting, "  Do I need   AS9100? ", client=client)
    prompt = client.calls[0]["messages"][0]["content"]
    assert '<attachment name="Statement of Work.pdf">' in prompt and prompt.endswith("Question: Do I need AS9100?")
    assert "fallbacks" not in client.calls[0] and "betas" not in client.calls[0]      # Haiku: no fallback
    assert client.calls[0]["output_config"]["effort"] == "low"
    assert [q["verified"] for q in out["quotes"]] == [True, False]
    saved = qa.history(posting["notice_id"])
    assert len(saved) == 1 and saved[0]["question"] == "Do I need AS9100?"
    assert "Statement of Work.pdf" in saved[0]["sources"]
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM api_calls WHERE kind='question'").fetchone()[0] == 1
    qa.forget(saved[0]["id"])
    assert qa.history(posting["notice_id"]) == []


def test_not_found_answers_have_no_quotes(posting):  # noqa: F811
    out = qa.ask(posting, "Is there a site visit?", client=FakeQA(
        {"answer": "The posting doesn't say. Ask the contracting officer.", "found": False,
         "quotes": [{"source": "Description", "quote": "something"}]}))
    assert out["found"] is False and out["quotes"] == []


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_refused_or_cut_off_answers_save_nothing(posting, stop):  # noqa: F811
    with pytest.raises(qa.QuestionError):
        qa.ask(posting, "What is due?", client=FakeQA(ANSWER, stop_reason=stop))
    assert qa.history(posting["notice_id"]) == []


def test_bad_questions_and_no_text_make_no_call(posting):  # noqa: F811
    client = FakeQA(ANSWER)
    for q in ["", "   ", "x" * 501]:
        with pytest.raises(qa.QuestionError):
            qa.ask(posting, q, client=client)
    with get_conn() as conn:
        conn.execute("UPDATE opportunities SET description=NULL WHERE notice_id=?", (posting["notice_id"],))
        opp = conn.execute("SELECT * FROM opportunities WHERE notice_id=?", (posting["notice_id"],)).fetchone()
    with pytest.raises(qa.QuestionError, match="nothing|no text"):
        qa.ask(opp, "What is due?", client=client)
    assert client.calls == []


def test_spend_cap_stops_questions(posting, monkeypatch):  # noqa: F811
    monkeypatch.setenv("AI_SPEND_CAP_USD", "0")
    client = FakeQA(ANSWER)
    with pytest.raises(qa.QuestionError, match="spend cap"):
        qa.ask(posting, "What is due?", client=client)
    assert client.calls == []


def test_garbled_answer_saves_nothing(posting):  # noqa: F811
    with pytest.raises(qa.QuestionError, match="garbled"):
        qa.ask(posting, "What is due?", client=FakeQA("not json"))
    assert qa.history(posting["notice_id"]) == []


def test_ask_tab_shows_answers(posting, files, shop_profile, monkeypatch):  # noqa: F811
    from tests.test_pages import assert_ok, run_page
    attachments.fetch(posting)
    qa.ask(posting, "Do I need AS9100?", client=FakeQA(ANSWER))
    at = run_page("views/detail.py", {"id": posting["notice_id"]})
    assert_ok(at)
    assert any(t.label == "Ask (1)" for t in at.tabs)
    text = " ".join(m.value for m in at.markdown)
    assert "Do I need AS9100?" in text and "Found in Statement of Work.pdf" in text
    assert "Couldn't find this exact text" in text
    assert any(b.label == "Ask" for b in at.button)
