"""The daily job, with every outside service replaced by a fake (no real calls)."""

import json

import pytest

import awards
import daily_run
import digest
import sam_pull
from db import get_conn
from tests.test_ai_briefs import FakeClient
from tests.test_awards import RAW


@pytest.fixture
def fakes(loaded_db, it_profile, monkeypatch, tmp_path):
    calls = {"pull": [], "desc": [], "awards": [], "email": []}

    def fake_pull(days=1, descriptions=0, max_pages=5):
        calls["pull"].append((days, max_pages))
        return {"new": 0, "updated": 0, "api_calls": 1, "errors": []}

    def fake_desc(notice_id):
        calls["desc"].append(notice_id)
        with get_conn() as conn:
            conn.execute("UPDATE opportunities SET description='Fake text' WHERE notice_id=?", (notice_id,))
        return "Fake text"

    monkeypatch.setattr(sam_pull, "pull", fake_pull)
    monkeypatch.setattr(sam_pull, "fetch_description", fake_desc)
    client = FakeClient()
    monkeypatch.setattr("ai_briefs._client", lambda: client)
    monkeypatch.setattr(awards, "_post", lambda url, body: calls["awards"].append(body) or RAW)
    monkeypatch.setattr(digest, "_post_json", lambda *a: calls["email"].append(a) or 200)
    monkeypatch.setattr(digest, "OUTBOX", tmp_path)
    monkeypatch.setenv("AI_BRIEFS_PER_RUN", "4")
    monkeypatch.setenv("DESCRIPTIONS_PER_RUN", "2")
    monkeypatch.setenv("USASPENDING_PER_RUN", "3")
    for k in ("RESEND_API_KEY", "SENDGRID_API_KEY", "DIGEST_TO"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(digest, "load_env", lambda: None)
    calls["client"] = client
    return calls


def test_full_run_uses_each_limit(fakes, tmp_path):
    assert daily_run.run() is True
    assert fakes["pull"] == [(1, 5)]
    assert len(fakes["desc"]) == 2
    with get_conn() as conn:
        briefs = conn.execute("SELECT COUNT(*) FROM ai_results WHERE kind='brief'").fetchone()[0]
        checklists = conn.execute("SELECT COUNT(*) FROM ai_results WHERE kind='checklist'").fetchone()[0]
    assert briefs == 4
    assert checklists >= 2            # the two fetched descriptions get checklists
    assert 1 <= len(fakes["awards"]) <= 3
    assert fakes["email"] == []        # no email service set up -> never sent
    assert list(tmp_path.glob("digest-*.html"))


def test_failed_pull_still_runs_other_steps(fakes, monkeypatch):
    def broken(**kw):
        raise sam_pull.SamError("SAM.gov is down")
    monkeypatch.setattr(sam_pull, "pull", broken)
    assert daily_run.run() is False
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM ai_results").fetchone()[0] > 0


def test_crashing_step_is_contained(fakes, monkeypatch):
    def crash(*a, **kw):
        raise RuntimeError("bug")
    monkeypatch.setattr(awards, "prefetch", crash)
    assert daily_run.run() is False
    assert fakes["pull"]                    # earlier steps ran
    assert digest.state.get("digest_last_built")   # later step ran too


def test_backfill_asks_for_90_days_within_limit(fakes, monkeypatch):
    monkeypatch.setenv("SAM_DAILY_CALL_LIMIT", "8")
    daily_run.run(backfill=True)
    days, pages = fakes["pull"][0]
    assert days == 90
    assert 1 <= pages <= 8 - 2           # leaves room for the 2 descriptions


def test_digest_not_built_twice_a_day(fakes, tmp_path):
    daily_run.run()
    first = digest.state.get("digest_last_built")
    daily_run.run()
    assert digest.state.get("digest_last_built") == first
