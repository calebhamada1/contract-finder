"""Smarter alerts: changes to tracked postings, and contracts ending soon (USAspending faked)."""

from datetime import date, timedelta

import pytest

import alerts
import awards
import digest
from db import get_conn
from pipeline import set_status

TODAY = date(2026, 12, 18)


def _track_and_amend(nid: str, field="response_deadline", old="2027-01-05T14:00:00-05:00",
                     new="2027-01-12T14:00:00-05:00"):
    set_status(1, nid, "Interested")
    with get_conn() as conn:
        key = conn.execute("SELECT solicitation_key FROM opportunities WHERE notice_id=?", (nid,)).fetchone()[0]
        conn.execute("""INSERT INTO notice_history (solicitation_key, notice_id, previous_notice_id, field,
                        old_value, new_value, changed_at) VALUES (?, ?, ?, ?, ?, ?, datetime('now'))""",
                     (key, nid, nid, field, old, new))


@pytest.fixture
def tracked(loaded_db, it_profile, descriptions):
    nid = next(iter(descriptions))
    _track_and_amend(nid)
    return nid


def test_changes_to_tracked_postings_show_until_seen(tracked):
    changes = alerts.tracked_changes(1)
    assert len(changes) == 1
    assert "Deadline" in changes[0]["text"] or "deadline" in changes[0]["text"]
    assert changes[0]["link_id"] == tracked
    alerts.mark_seen(1)
    assert alerts.tracked_changes(1) == []
    _track_and_amend(tracked, "set_aside", "", "Total Small Business Set-Aside")   # a newer change shows again
    assert len(alerts.tracked_changes(1)) == 1
    assert len(alerts.tracked_changes(1, unseen_only=False)) == 2


def test_untracked_or_archived_postings_dont_alert(tracked):
    set_status(1, tracked, "Archived")
    assert alerts.tracked_changes(1) == []


def test_changes_before_tracking_are_ignored(loaded_db, it_profile, descriptions):
    nid = next(iter(descriptions))
    with get_conn() as conn:
        conn.execute("INSERT INTO notice_history (solicitation_key, notice_id, field, old_value, new_value, changed_at) "
                     "VALUES (NULL, ?, 'title', 'a', 'b', '2020-01-01')", (nid,))
    set_status(1, nid, "Interested")
    assert alerts.tracked_changes(1) == []


def test_digest_lists_tracked_changes(tracked):
    d = digest.build()
    assert len(d.changes) == 1 and "change to postings you track" in d.subject()
    assert "Changes to postings you" in digest.render_html(d, "http://x")


def test_dashboard_shows_tracked_changes(tracked):
    from tests.test_pages import assert_ok, run_page
    at = run_page("views/matches.py")
    assert_ok(at)
    assert any("Changes to postings you're tracking (1)" in m.value for m in at.markdown)
    next(b for b in at.button if b.label == "Mark as seen").click().run()
    assert alerts.tracked_changes(1) == []


# ---------- contracts ending soon ----------

def award(i, end, amount=500_000):
    return {"Award ID": f"A{i}", "Recipient Name": f"INCUMBENT {i} LLC", "Award Amount": amount,
            "Start Date": "2024-01-01", "End Date": end, "Awarding Agency": "Department of Veterans Affairs",
            "Awarding Sub Agency": "Veterans Health Administration", "Description": f"IT SUPPORT {i}",
            "NAICS": {"code": "541512"}, "generated_internal_id": f"CONT_AWD_{i}"}


def test_size_bands_cover_the_range():
    b = alerts.bands(150_000, 25_000_000)
    assert b[0][0] == 150_000 and b[-1][1] == 25_000_000 and len(b) == 3
    assert all(lo < hi for lo, hi in b) and all(b[i][1] == b[i + 1][0] for i in range(2))


def test_only_contracts_ending_in_window_are_kept():
    rows = [award(1, (TODAY + timedelta(days=10)).isoformat()),    # too soon
            award(2, (TODAY + timedelta(days=200)).isoformat()),
            award(3, (TODAY + timedelta(days=45)).isoformat()),
            award(3, (TODAY + timedelta(days=45)).isoformat()),    # duplicate
            award(4, (TODAY + timedelta(days=500)).isoformat()),   # too far
            award(5, None)]
    out = alerts.ending_soon(rows, TODAY)
    assert [o["award_id"] for o in out] == ["A3", "A2"]             # soonest first
    assert out[0]["incumbent"] == "Incumbent 3 Llc" and out[0]["link"].endswith("CONT_AWD_3")


@pytest.fixture
def fake_usaspending(monkeypatch):
    bodies = []
    soon = (date.today() + timedelta(days=90)).isoformat()

    def fake(url, body):
        bodies.append(body)
        return {"results": [award(len(bodies), soon)], "page_metadata": {"hasNext": False}}

    monkeypatch.setattr(awards, "_post", fake)
    return bodies


def test_recompetes_are_cached_for_a_week(loaded_db, it_profile, fake_usaspending):
    from company import load_profile
    p = load_profile()
    out = alerts.recompetes(p)
    assert len(out["items"]) == 3 and len(fake_usaspending) == 3     # one call per size band
    body = fake_usaspending[0]
    assert body["filters"]["naics_codes"] == {"require": p["naics_codes"]}
    assert body["filters"]["award_amounts"][0]["lower_bound"] == alerts.DEFAULT_MIN_SIZE
    alerts.recompetes(p)
    assert len(fake_usaspending) == 3                                  # cached
    alerts.recompetes(p, force=True)
    assert len(fake_usaspending) == 6
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM api_calls WHERE kind='recompetes'").fetchone()[0] == 6


def test_recompetes_respect_the_usaspending_limit(loaded_db, it_profile, fake_usaspending, monkeypatch):
    from company import load_profile
    monkeypatch.setenv("USASPENDING_DAILY_CALL_LIMIT", "1")
    with pytest.raises(awards.AwardsError):
        alerts.recompetes(load_profile())


def test_recompetes_page(loaded_db, it_profile, fake_usaspending):
    from tests.test_pages import assert_ok, run_page
    at = run_page("views/recompetes.py")
    assert_ok(at)
    assert fake_usaspending == []                                      # opening the page never calls the API
    next(b for b in at.button if b.label == "Look them up").click().run()
    assert_ok(at)
    assert len(fake_usaspending) == 3
    assert at.dataframe and len(at.dataframe[0].value) == 3
