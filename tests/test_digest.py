"""Email digest: what goes in it, the HTML, the outbox, and that it never sends without setup."""

from datetime import datetime, timedelta, timezone

import pytest

import digest
import state
from db import get_conn
from scoring import score_all


@pytest.fixture
def ready(loaded_db, it_profile):
    score_all()
    with get_conn() as conn:
        # Make every posting "new" and give the top match a deadline 3 days out.
        conn.execute("UPDATE opportunities SET first_seen_at = datetime('now', '-1 hour')")
        top = conn.execute("""SELECT o.notice_id FROM matches m JOIN opportunities o ON o.notice_id = m.opportunity_id
                              WHERE m.fit_score >= 50 AND COALESCE(o.is_latest,1)=1 ORDER BY m.fit_score DESC LIMIT 1""").fetchone()
    return top[0] if top else None


def test_build_collects_new_matches_and_closing(ready):
    from pipeline import set_status
    with get_conn() as conn:
        soon = conn.execute("""SELECT notice_id FROM opportunities WHERE deadline_utc BETWEEN datetime('now')
                               AND datetime('now', '+6 days') AND COALESCE(is_latest,1)=1 LIMIT 1""").fetchone()
        if not soon:
            nid = conn.execute("SELECT notice_id FROM opportunities WHERE COALESCE(is_latest,1)=1 LIMIT 1").fetchone()[0]
            conn.execute("UPDATE opportunities SET deadline_utc=datetime('now','+3 days'), active='Yes' WHERE notice_id=?", (nid,))
        else:
            nid = soon[0]
    set_status(1, nid, "Bidding")
    d = digest.build()
    assert d.new_total >= len(d.new_matches) > 0
    assert len(d.new_matches) <= digest.MAX_NEW
    assert all(o["fit_score"] >= digest.MATCH for o in d.new_matches)
    assert [o["fit_score"] for o in d.new_matches] == sorted((o["fit_score"] for o in d.new_matches), reverse=True)
    assert nid in [o["notice_id"] for o in d.closing]
    assert "new match" in d.subject()


def test_html_has_links_and_unsubscribe(ready, monkeypatch):
    monkeypatch.setenv("APP_URL", "https://cf.example.test")
    d = digest.build()
    text = digest.render_html(d)
    assert text.startswith("<!DOCTYPE html>")
    assert f"https://cf.example.test/detail?id={d.new_matches[0]['notice_id']}" in text
    assert "Unsubscribe" in text and "/digest?unsubscribe=1" in text
    assert "Bluefin Network Services (test)" in text


def test_weekly_window_is_wider(ready):
    with get_conn() as conn:
        conn.execute("UPDATE opportunities SET first_seen_at = datetime('now', '-3 days')")
    assert digest.build(freq="daily").new_total == 0
    assert digest.build(freq="weekly").new_total > 0


def test_run_writes_outbox_and_does_not_send_without_setup(ready, tmp_path, monkeypatch):
    for k in ("RESEND_API_KEY", "SENDGRID_API_KEY", "DIGEST_TO"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(digest, "load_env", lambda: None)   # ignore any real .env
    sent = []
    monkeypatch.setattr(digest, "_post_json", lambda *a: sent.append(a) or 200)
    out = digest.run(outbox=tmp_path)
    assert sent == []
    assert "Not sent" in out["status"]
    assert (tmp_path / out["path"].split("\\")[-1].split("/")[-1]).exists()
    assert state.get("digest_last_built")
    # Right after a digest, nothing is new any more.
    assert digest.build().new_total == 0


def test_send_uses_resend_when_set_up(ready, monkeypatch):
    monkeypatch.setattr(digest, "load_env", lambda: None)
    monkeypatch.setenv("RESEND_API_KEY", "test-not-real")
    monkeypatch.setenv("DIGEST_TO", "owner@example.test")
    calls = []
    monkeypatch.setattr(digest, "_post_json", lambda url, headers, body: calls.append((url, body)) or 200)
    assert digest.send("Subject", "<p>hi</p>").startswith("Sent to owner@example.test")
    assert calls[0][0] == "https://api.resend.com/emails" and calls[0][1]["to"] == ["owner@example.test"]


def test_due_rules(ready):
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)   # a Friday
    assert digest.due(now)
    state.put("digest_last_built", "2026-12-18 06:00:00")
    assert not digest.due(now)
    assert digest.due(now + timedelta(days=1))
    state.put("digest_frequency", "weekly")
    assert not digest.due(now + timedelta(days=1))
    assert digest.due(now + timedelta(days=3))   # Monday
    state.put("digest_enabled", "0")
    assert not digest.due(now + timedelta(days=30))


def test_digest_page_unsubscribe(ready):
    from tests.test_pages import assert_ok, run_page
    at = run_page("views/digest.py", {"unsubscribe": "1"})
    assert_ok(at)
    assert state.get("digest_enabled") == "0"
    assert any("unsubscribed" in s.value for s in at.success)


def test_excellent_fits_in_subject_and_dashboard(ready):
    from tests.test_pages import assert_ok, run_page
    with get_conn() as conn:
        conn.execute("UPDATE matches SET fit_score = 95 WHERE opportunity_id = ?", (ready,))
    d = digest.build()
    assert d.subject().startswith("Contract Finder: 1 excellent fit (90+)")
    at = run_page("views/matches.py")
    assert_ok(at)
    assert any("Excellent fit (90+)" in m.value for m in at.markdown)
