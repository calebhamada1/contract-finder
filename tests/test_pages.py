"""Page smoke test: every page runs without raising, against a test database.

Pages run through app.py (not on their own), so st.page_link can find the other pages.
"""

import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import ROOT

PAGES = ["views/matches.py", "views/market.py", "views/postings.py", "views/search.py",
         "views/pipeline_board.py", "views/digest.py", "views/recompetes.py", "views/competitors.py", "views/forecasts.py", "views/profile.py", "views/how_scoring.py", "views/about.py"]


def run_page(page: str, query: dict | None = None) -> AppTest:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.run()
    if query:
        for k, v in query.items():
            at.query_params[k] = v
    at.switch_page(page).run()
    return at


def assert_ok(at: AppTest) -> None:
    assert not at.exception, [e.value for e in at.exception]
    # app.py catches page errors and shows a friendly message; that still counts as a failure here.
    assert not any("Something went wrong" in e.value for e in at.error), "page raised; see logs/app.log"


@pytest.mark.parametrize("page", PAGES)
def test_page_runs_with_data(page, loaded_db, it_profile):
    from scoring import score_all
    score_all()
    assert_ok(run_page(page))


@pytest.mark.parametrize("page", PAGES)
def test_page_runs_on_empty_database(page):
    assert_ok(run_page(page))


def test_posting_page_runs(loaded_db, it_profile, postings):
    from scoring import score_all
    score_all()
    for rec in postings[:5]:
        assert_ok(run_page("views/detail.py", {"id": rec["noticeId"]}))


def test_posting_page_without_id():
    assert_ok(run_page("views/detail.py"))


def test_pages_use_the_test_database(loaded_db, it_profile):
    """The real database's company is 'Sample IT Co'; the test one is made up."""
    from scoring import score_all
    score_all()
    at = run_page("views/matches.py")
    text = " ".join(m.value for m in at.markdown)
    assert "Bluefin Network Services (test)" in text
    assert "Sample IT Co" not in text


def test_posting_page_shows_amendment_history(loaded_db, it_profile):
    import db
    with db.get_conn() as conn:
        older = conn.execute("""SELECT notice_id FROM opportunities WHERE is_latest = 0 LIMIT 1""").fetchone()[0]
        newer = conn.execute("""SELECT o.notice_id FROM opportunities o JOIN opportunities x
                                ON x.solicitation_key = o.solicitation_key AND x.notice_id = ?
                                WHERE o.is_latest = 1""", (older,)).fetchone()[0]
    at = run_page("views/detail.py", {"id": older})
    assert_ok(at)
    assert any("older version" in w.value for w in at.warning)
    at = run_page("views/detail.py", {"id": newer})
    assert_ok(at)
    labels = [t.label for t in at.tabs]
    assert any(lbl.startswith("History (") and lbl != "History (0)" for lbl in labels)
    assert any("New version posted" in m.value for m in at.markdown)


def test_search_page_highlights_and_saves(loaded_db, it_profile):
    import state
    from db import get_conn
    from scoring import score_all
    with get_conn() as conn:  # the fixture's only "software" posting has a real deadline; keep it open
        conn.execute("UPDATE opportunities SET response_deadline='2099-01-01T12:00:00-05:00', "
                     "deadline_utc='2099-01-01 17:00:00' WHERE lower(title) LIKE '%software%'")
    score_all()
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.run()
    at.switch_page("views/search.py").run()
    at.text_input(key="sr_query").input("software").run()
    assert_ok(at)
    assert any("<mark>" in m.value for m in at.markdown)
    at.text_input(key="sr_save_name").input("Software buys").run()
    next(b for b in at.button if b.key == "sr_save_btn").click().run()
    assert_ok(at)
    assert [s["name"] for s in state.saved_searches(1)] == ["Software buys"]


def test_quick_actions_save_and_hide(loaded_db, it_profile):
    import db
    from scoring import score_all
    score_all()
    at = run_page("views/postings.py")
    save = next(b for b in at.button if b.key and b.key.startswith("save_ap_"))
    nid = save.key.removeprefix("save_ap_")
    save.click().run()
    assert_ok(at)
    with db.get_conn() as conn:
        assert conn.execute("SELECT status FROM pipeline WHERE opportunity_id=?", (nid,)).fetchone()[0] == "Interested"
    hide = next(b for b in at.button if b.key and b.key.startswith("nfm_ap_"))
    hidden_id = hide.key.removeprefix("nfm_ap_")
    hide.click().run()
    assert_ok(at)
    assert not any(b.key == f"nfm_ap_{hidden_id}" for b in at.button)   # gone from the list


def test_pipeline_board_with_items(loaded_db, it_profile, postings):
    from pipeline import set_details, set_status
    from scoring import score_all
    score_all()
    set_status(1, postings[0]["noticeId"], "Interested")
    set_status(1, postings[1]["noticeId"], "Bidding")
    set_details(1, postings[1]["noticeId"], "2027-01-02", "Pat (test)")
    set_status(1, postings[2]["noticeId"], "Won")
    at = run_page("views/pipeline_board.py")
    assert_ok(at)
    assert any("Owner: Pat (test)" in m.value for m in at.markdown)
    box = next(s for s in at.selectbox if s.key == f"move_{postings[0]['noticeId']}")
    box.set_value("Pending").run()
    assert_ok(at)
    from pipeline import get_entry
    assert get_entry(1, postings[0]["noticeId"])["status"] == "Pending"


def test_exports(loaded_db, it_profile, postings):
    from export import matches_csv, pipeline_csv
    from pipeline import set_status
    from scoring import score_all
    score_all()
    set_status(1, postings[0]["noticeId"], "Interested")
    assert pipeline_csv(1).splitlines()[0].startswith("status,owner")
    assert len(pipeline_csv(1).splitlines()) == 2
    assert matches_csv(1, 0).splitlines()[0].startswith("fit_score")


def test_posting_page_shows_ai_brief_and_checklist(loaded_db, shop_profile, descriptions):
    """With a saved brief and checklist, the page shows the bid call, AI label, source link and ticks."""
    import json
    import ai_briefs
    import db
    from scoring import score_all
    score_all()
    nid = next(iter(descriptions))
    brief = ai_briefs.parse_brief({
        "summary_lines": ["Buys 40 brackets.", "Ships to Norfolk."],
        "facts": {"quantity": "40 each", "delivery_date": "", "place": "", "estimated_value": "",
                  "contact": "", "question_deadline": "Jan 5"},
        "bid": {"recommendation": "No bid", "confidence": "High", "reasons": []}})
    checklist = ai_briefs.parse_checklist({"items": [{"category": "deadline", "item": "Questions due", "due": "Jan 5"}]})
    with db.get_conn() as conn:
        for kind, res, company in (("brief", brief, 1), ("checklist", checklist, 0)):
            conn.execute("INSERT INTO ai_results (notice_id, kind, model, prompt_version, company_id, result, cost_usd) "
                         "VALUES (?, ?, 'claude-haiku-5-5', 'v-test', ?, ?, 0.0003)",
                         (nid, kind, company, json.dumps(res)))
    ai_briefs.set_tick(1, nid, checklist["items"][0]["key"], True)
    at = run_page("views/detail.py", {"id": nid})
    assert_ok(at)
    text = " ".join(m.value for m in at.markdown)
    assert "No bid" in text and "AI-written" in text
    assert any("Checklist (1)" == t.label for t in at.tabs)
    box = next(c for c in at.checkbox if "Questions due" in c.label)
    assert box.value is True
    box.uncheck().run()
    assert ai_briefs.ticks(1, nid) == set()
    assert_ok(run_page("views/about.py"))


def test_feedback_button_saves_locally(loaded_db, it_profile):
    import state
    at = run_page("views/about.py")
    assert_ok(at)
    at.text_area[0].input("The pipeline board needs drag and drop")   # form values send with the submit click
    next(b for b in at.button if b.label == "Save feedback").click().run()
    assert_ok(at)
    notes = state.feedback_notes()
    assert notes and notes[0]["text"] == "The pipeline board needs drag and drop"
    assert notes[0]["page"] == "About"
