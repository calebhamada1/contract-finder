"""Database setup for Contract Finder (SQLite)."""

import os
import sqlite3
from pathlib import Path

# Tests point CONTRACT_FINDER_DB at a throwaway file so they never touch the real data.
DB_PATH = Path(os.environ.get("CONTRACT_FINDER_DB") or Path(__file__).parent / "contract_finder.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    name              TEXT NOT NULL,
    description       TEXT,
    naics_codes       TEXT,   -- comma-separated, e.g. "541511,541512"
    keywords          TEXT,   -- comma-separated capability keywords
    set_asides        TEXT,   -- comma-separated set-aside codes they qualify for
    states            TEXT,   -- comma-separated state codes, e.g. "VA,MD,DC"
    min_contract_size INTEGER,
    max_contract_size INTEGER,
    created_at        TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS opportunities (
    notice_id          TEXT PRIMARY KEY,   -- SAM.gov noticeId
    title              TEXT,
    solicitation_number TEXT,
    agency             TEXT,               -- fullParentPathName
    notice_type        TEXT,               -- e.g. Solicitation, Sources Sought
    naics_code         TEXT,
    set_aside_code     TEXT,
    set_aside          TEXT,               -- human-readable set-aside
    pop_city           TEXT,               -- place of performance
    pop_state          TEXT,
    pop_zip            TEXT,
    pop_country        TEXT,
    posted_date        TEXT,
    response_deadline  TEXT,
    active             TEXT,
    sam_link           TEXT,
    description_url    TEXT,               -- SAM gives a link; text fetched separately
    description        TEXT,
    ai_summary         TEXT,               -- filled in later (step 6)
    key_facts          TEXT,               -- filled in later (step 6), JSON
    raw_json           TEXT,               -- full SAM record, in case we need more fields
    first_seen_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at         TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_opp_posted ON opportunities(posted_date);
CREATE INDEX IF NOT EXISTS idx_opp_naics  ON opportunities(naics_code);

CREATE TABLE IF NOT EXISTS matches (
    company_id     INTEGER NOT NULL REFERENCES companies(id),
    opportunity_id TEXT    NOT NULL REFERENCES opportunities(notice_id),
    fit_score      INTEGER NOT NULL,       -- 0-100
    reasons        TEXT,                   -- JSON list of strings
    scored_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (company_id, opportunity_id)
);

CREATE TABLE IF NOT EXISTS pipeline (
    company_id     INTEGER NOT NULL REFERENCES companies(id),
    opportunity_id TEXT    NOT NULL REFERENCES opportunities(notice_id),
    status         TEXT NOT NULL DEFAULT 'Interested'
        CHECK (status IN ('Interested','Pending','Bidding','Won','Lost','Archived','Deleted')),
    notes          TEXT,
    created_at     TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at     TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (company_id, opportunity_id)
);

CREATE TABLE IF NOT EXISTS pipeline_events (   -- every status change, for history
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id     INTEGER NOT NULL,
    opportunity_id TEXT    NOT NULL,
    status         TEXT    NOT NULL,
    at             TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_events_opp ON pipeline_events(company_id, opportunity_id);

CREATE TABLE IF NOT EXISTS pull_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    pulled_at    TEXT DEFAULT CURRENT_TIMESTAMP,
    posted_from  TEXT,
    posted_to    TEXT,
    total_on_sam INTEGER,
    fetched      INTEGER,
    new_records  INTEGER,
    api_calls    INTEGER
);
"""


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA)


if __name__ == "__main__":
    init_db()
    print(f"Database ready at {DB_PATH}")
