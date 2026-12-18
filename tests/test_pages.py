"""Page smoke test: every page runs without raising, against a test database.

Pages run through app.py (not on their own), so st.page_link can find the other pages.
"""

import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import ROOT

PAGES = ["views/matches.py", "views/market.py", "views/postings.py", "views/search.py",
         "views/pipeline_board.py", "views/profile.py"]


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
    assert any("History" in s.value for s in at.subheader)
