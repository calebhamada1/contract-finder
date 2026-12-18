"""Shared test setup.

Every test gets its own empty SQLite file, so tests never touch contract_finder.db
and never depend on each other. No test talks to SAM.gov, Anthropic or USAspending.
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
sys.path.insert(0, str(ROOT))

import db  # noqa: E402


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    """Point the app at a fresh database file for this one test."""
    path = tmp_path / "test.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setenv("CONTRACT_FINDER_DB", str(path))
    # Keep network-using code from finding real keys during tests.
    monkeypatch.setenv("SAM_API_KEY", "test-key-not-real")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")

    # No test may use the internet: any real HTTP request fails loudly. Tests fake the services
    # one level up (sam_pull.http_get, awards._post, attachments._download, the Anthropic client).
    def no_network(*args, **kwargs):
        raise RuntimeError("A test tried to use the internet. Fake the call instead.")
    monkeypatch.setattr("urllib.request.urlopen", no_network)
    db.init_db()
    return path


@pytest.fixture
def postings() -> list[dict]:
    return json.loads((FIXTURES / "postings.json").read_text(encoding="utf-8"))


@pytest.fixture
def descriptions() -> dict[str, str]:
    return json.loads((FIXTURES / "descriptions.json").read_text(encoding="utf-8"))


@pytest.fixture
def loaded_db(postings, descriptions):
    """Database filled with the fixture postings plus the saved descriptions."""
    from sam_pull import save_records
    with db.get_conn() as conn:
        save_records(conn, postings)
        for nid, text in descriptions.items():
            conn.execute("UPDATE opportunities SET description=? WHERE notice_id=?", (text, nid))
    return postings


@pytest.fixture
def it_profile():
    """Made-up IT services company (test data only)."""
    from company import save_profile
    save_profile("Bluefin Network Services (test)", "IT help desk and cybersecurity",
                 ["5415", "541519", "518210"], ["help desk", "cybersecurity", "software", "network"],
                 ["Service-Disabled Veteran-Owned (SDVOSB)"], ["VA", "MD", "DC"], 0, 0)


@pytest.fixture
def shop_profile():
    """Made-up machine shop (test data only): makes parts, so it gets the defense-manufacturer boost."""
    from company import save_profile, save_profile_extras
    save_profile("Harbor Precision Machining (test)", "CNC machined parts for aerospace and defense",
                 ["332710", "332721", "336413"], ["machined parts", "bushing", "bracket", "housing", "gear"],
                 ["Small Business"], [], 0, 0)
    save_profile_extras(primary_naics="332710", psc_codes=["30", "31", "53", "16", "28", "59"],
                        processes=["CNC machining", "welding"], quality_certs=["AS9100", "ISO 9001"])
