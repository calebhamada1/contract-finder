"""Win/loss tracking: saving results, the track record, and wins nudging the score."""

import pytest

import outcomes
from db import get_conn
from feedback import learned_weights, nudge
from pipeline import set_status


@pytest.fixture
def three(loaded_db, it_profile, postings):
    ids = [p["noticeId"] for p in postings[:3]]
    for nid, status in zip(ids, ["Won", "Lost", "Archived"]):
        set_status(1, nid, status)
    outcomes.save(1, ids[0], "Won", "Best price", our_price=250_000)
    outcomes.save(1, ids[1], "Lost", "Price", our_price=110_000, winning_price=100_000, winner="Acme Federal (test)")
    outcomes.save(1, ids[2], "No bid", "Not enough time")
    return ids


def test_track_record(three):
    r = outcomes.track_record(1)
    assert r["counts"] == {"Won": 1, "Lost": 1, "No bid": 1}
    assert r["win_rate"] == 0.5 and r["won_value"] == 250_000
    assert r["loss_reasons"] == [("Price", 1)] and r["no_bid_reasons"] == [("Not enough time", 1)]
    assert r["price_gap"] == pytest.approx(0.10)                  # 10% above the winner
    assert r["winners"] == [("Acme Federal (test)", 1)]
    assert sum(sum(v.values()) for v in r["by_agency"].values()) == 3


def test_saving_again_updates_the_result(three):
    outcomes.save(1, three[1], "Lost", "Technical approach")
    assert outcomes.get(1, three[1])["reason"] == "Technical approach"
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM bid_outcomes").fetchone()[0] == 3


def test_bad_outcome_or_reason_is_refused(loaded_db):
    with pytest.raises(ValueError):
        outcomes.save(1, "x", "Maybe")
    with pytest.raises(ValueError):
        outcomes.save(1, "x", "No bid", "Price")      # "Price" is a reason to lose, not to pass


def test_no_record_yet(loaded_db, it_profile):
    r = outcomes.track_record(1)
    assert r["rows"] == [] and r["win_rate"] is None


def test_wins_count_more_than_interest(loaded_db, it_profile, postings):
    won, other = postings[0], postings[1]
    set_status(1, won["noticeId"], "Interested")
    with get_conn() as conn:
        before = learned_weights(conn, 1)
    set_status(1, won["noticeId"], "Won")
    with get_conn() as conn:
        after = learned_weights(conn, 1)
        opp = dict(conn.execute("SELECT * FROM opportunities WHERE notice_id=?", (won["noticeId"],)).fetchone())
    word = next(iter(__import__("feedback").words(won["title"])), None)
    if word:
        assert after[0][word] == 3 * before[0][word]
    office = __import__("feedback").office(opp["agency"])
    assert after[1][office] == 3 * before[1][office]
    # a posting from the same buying office now gets a bigger nudge
    twin = {**opp, "notice_id": "twin", "title": other["title"]}
    assert nudge(twin, after)[0] >= nudge(twin, before)[0]


def test_result_form_and_track_record_pages(three):
    from tests.test_pages import assert_ok, run_page
    at = run_page("views/detail.py", {"id": three[1]})
    assert_ok(at)
    assert any("Record what happened" in e.label for e in at.expander)
    assert any(b.label == "Save result" for b in at.button)
    at = run_page("views/pipeline_board.py")
    assert_ok(at)
    text = " ".join(m.value for m in at.markdown)
    assert "Your track record" in text and "50%" in text and "Acme Federal (test)" in text
