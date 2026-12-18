"""Amendment history: linking versions, recording changes, showing only the latest."""

import copy

import db
import history
from sam_pull import save_records


def rec(nid, sol="W912-27-Q-0001", deadline="2027-01-05T12:00:00-05:00", posted="2026-12-10",
        ntype="Solicitation", title="Pump parts", agency="DEPT OF DEFENSE.DEPT OF THE ARMY"):
    return {"noticeId": nid, "solicitationNumber": sol, "responseDeadLine": deadline, "postedDate": posted,
            "type": ntype, "title": title, "fullParentPathName": agency, "active": "Yes"}


def test_solicitation_key_rules():
    assert history.solicitation_key("w912 27 q", "DEPT OF DEFENSE.ARMY") == "W91227Q|DEPT OF DEFENSE"
    assert history.solicitation_key("", "X") is None
    assert history.solicitation_key("N/A", "X") is None
    assert history.solicitation_key(None, None) is None


def test_amendment_links_and_records_deadline_move():
    with db.get_conn() as conn:
        save_records(conn, [rec("a1")])
        r = save_records(conn, [rec("a2", deadline="2027-01-12T12:00:00-05:00", posted="2026-12-12")])
        assert r.new == 1
        latest = dict(conn.execute("SELECT notice_id, is_latest FROM opportunities").fetchall())
        assert latest == {"a1": 0, "a2": 1}
        changes = history.for_posting(conn, "a2", history.solicitation_key("W912-27-Q-0001", "DEPT OF DEFENSE"))
    texts = [c["text"] for c in changes]
    assert "Deadline moved from Jan 05 to Jan 12".replace(" 0", " ") in texts
    assert any(t.startswith("New version posted") for t in texts)
    assert history.headline(changes) == "Deadline moved from Jan 5 to Jan 12"


def test_same_notice_id_with_changed_field_is_an_update():
    r1 = rec("b1")
    r2 = copy.deepcopy(r1)
    r2["title"] = "Pump parts (revised)"
    with db.get_conn() as conn:
        save_records(conn, [r1])
        res = save_records(conn, [r2])
        assert res.new == 0 and res.updated == 1
        rows = conn.execute("SELECT field, old_value, new_value FROM notice_history").fetchall()
    assert [tuple(x) for x in rows] == [("title", "Pump parts", "Pump parts (revised)")]


def test_same_notice_unchanged_records_nothing():
    with db.get_conn() as conn:
        save_records(conn, [rec("c1")])
        save_records(conn, [rec("c1")])
        assert conn.execute("SELECT COUNT(*) FROM notice_history").fetchone()[0] == 0


def test_different_agencies_with_same_number_are_not_linked():
    with db.get_conn() as conn:
        save_records(conn, [rec("d1", agency="DEPT OF DEFENSE.X"), rec("d2", agency="VETERANS AFFAIRS.Y")])
        assert conn.execute("SELECT COUNT(*) FROM opportunities WHERE is_latest=1").fetchone()[0] == 2


def test_same_day_versions_later_stage_wins():
    with db.get_conn() as conn:
        save_records(conn, [rec("e2", ntype="Solicitation"), rec("e1", ntype="Presolicitation")])
        assert conn.execute("SELECT notice_id FROM opportunities WHERE is_latest=1").fetchone()[0] == "e2"


def test_fixture_amendment_groups_show_one_latest(loaded_db):
    with db.get_conn() as conn:
        groups = conn.execute("""SELECT solicitation_key, SUM(is_latest) FROM opportunities
                                 WHERE solicitation_key IS NOT NULL GROUP BY 1 HAVING COUNT(*) > 1""").fetchall()
    assert groups and all(n == 1 for _, n in groups)


def test_describe_plain_words():
    assert history.describe("set_aside", None, "8(a)") == "Set-aside added: 8(a)"
    assert history.describe("active", "Yes", "No") == "Posting was marked inactive"
    assert history.describe("response_deadline", "2027-01-05", None) == "Deadline removed"


def test_ago():
    from datetime import datetime, timezone
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    assert history.ago("2026-12-16 12:00:00", now) == "2 days ago"
    assert history.ago("2026-12-17", now) == "yesterday"
    assert history.ago("2026-12-18 11:30:00", now) == "30 min ago"
    assert history.ago(None, now) == ""
