"""The daily job, with every outside service replaced by a fake (no real calls)."""

import json

import pytest

import attachments
import awards
import daily_run
import digest
import sam_pull
from db import get_conn
from tests.test_ai_briefs import FakeClient
from tests.test_awards import RAW


@pytest.fixture
def fakes(loaded_db, it_profile, monkeypatch, tmp_path):
    calls = {"pull": [], "desc": [], "awards": [], "email": [], "files": []}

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
    monkeypatch.setattr(attachments, "_download",
                        lambda url: calls["files"].append(url) or (b"Fake attachment text " * 20, "Fake.txt", "text/plain"))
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
    lookups = [b for b in fakes["awards"] if "award_amounts" not in b["filters"]]
    ending = [b for b in fakes["awards"] if "award_amounts" in b["filters"]]
    assert 1 <= len(lookups) <= 3      # past awards for top matches (USASPENDING_PER_RUN)
    assert len(ending) == 3            # weekly "contracts ending soon" refresh: one call per size band
    daily_run.run()
    assert len([b for b in fakes["awards"] if "award_amounts" in b["filters"]]) == 3   # not again within a week
    assert fakes["files"]              # attachments of top matches were "downloaded" (faked)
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


def test_tracked_postings_get_files_matrix_and_competition(fakes):
    from company import load_profile
    from pipeline import set_status
    cid = load_profile()["id"]
    with get_conn() as conn:
        opp = conn.execute("SELECT * FROM opportunities WHERE naics_code IS NOT NULL LIMIT 1").fetchone()
        raw = json.loads(opp["raw_json"])
        raw["resourceLinks"] = ["https://sam.gov/api/prod/opps/v3/opportunities/resources/files/zz/download"]
        conn.execute("UPDATE opportunities SET raw_json=?, deadline_utc='2999-01-01 00:00:00' WHERE notice_id=?",
                     (json.dumps(raw), opp["notice_id"]))
    set_status(cid, opp["notice_id"], "Bidding")
    assert daily_run.run() is True
    assert raw["resourceLinks"][0] in fakes["files"]                    # its file was read first
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM ai_results WHERE kind='compliance' AND notice_id=?",
                            (opp["notice_id"],)).fetchone()[0] == 1
    assert any("keywords" in b["filters"] or "naics_codes" in b["filters"] and "award_amounts" not in b["filters"]
               for b in fakes["awards"])
    import competitors
    assert competitors.cached_for_posting(opp) is not None
