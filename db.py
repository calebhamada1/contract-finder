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


# ---- Additions after v1 ------------------------------------------------------
# Everything below is additive and safe to run again and again: new tables use
# IF NOT EXISTS, and new columns are only added after checking they aren't there.
# Never drop, rename or retype anything here; the live database upgrades through this.
SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS notice_history (   -- what changed between versions of a posting
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    solicitation_key   TEXT,               -- links amendments (solicitation number + agency)
    notice_id          TEXT NOT NULL,      -- the version where the change showed up
    previous_notice_id TEXT,               -- the version it changed from (same ID if updated in place)
    field              TEXT NOT NULL,      -- e.g. response_deadline, title, version
    old_value          TEXT,
    new_value          TEXT,
    changed_at         TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_history_key    ON notice_history(solicitation_key);
CREATE INDEX IF NOT EXISTS idx_history_notice ON notice_history(notice_id);

CREATE TABLE IF NOT EXISTS users (            -- unused in v1; ready for company accounts later
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER REFERENCES companies(id),
    name       TEXT,
    email      TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS api_calls (        -- every outside API call, so we can stay under limits
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    service TEXT NOT NULL,                    -- 'sam', 'usaspending', 'anthropic'
    kind    TEXT,                             -- 'search', 'description', ...
    at      TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_api_calls ON api_calls(service, at);

CREATE TABLE IF NOT EXISTS feedback (         -- "Interested" / "Not for me" clicks, to nudge scores
    company_id     INTEGER NOT NULL,
    opportunity_id TEXT    NOT NULL,
    kind           TEXT    NOT NULL CHECK (kind IN ('interested', 'not_for_me')),
    at             TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (company_id, opportunity_id)
);

CREATE TABLE IF NOT EXISTS app_state (        -- small settings, e.g. when you last visited
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS saved_searches (   -- named searches that work like alerts
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id     INTEGER NOT NULL,
    name           TEXT NOT NULL,
    query          TEXT NOT NULL,
    filters        TEXT,                      -- JSON, e.g. {"types": [...]}
    in_digest      INTEGER DEFAULT 1,
    created_at     TEXT DEFAULT CURRENT_TIMESTAMP,
    last_viewed_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS usage_counts (     -- local usage counter: page views, saved searches...
    day   TEXT NOT NULL,
    event TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, event)
);

CREATE TABLE IF NOT EXISTS ai_results (       -- every Claude answer, saved so it's paid for once
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_id      TEXT    NOT NULL,
    kind           TEXT    NOT NULL,          -- 'brief' (summary + facts + bid/no-bid) or 'checklist'
    model          TEXT    NOT NULL,          -- which Claude model wrote it
    prompt_version TEXT    NOT NULL,          -- bumps when the prompt changes, so old answers aren't reused
    company_id     INTEGER NOT NULL DEFAULT 0,-- whose profile it was judged against (0 = not company-specific)
    result         TEXT    NOT NULL,          -- JSON
    input_tokens   INTEGER,
    output_tokens  INTEGER,
    cost_usd       REAL,
    created_at     TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (notice_id, kind, model, prompt_version, company_id)
);
CREATE INDEX IF NOT EXISTS idx_ai_notice ON ai_results(notice_id, kind);

CREATE TABLE IF NOT EXISTS award_cache (      -- past awards from USAspending, one row per lookup
    cache_key  TEXT PRIMARY KEY,              -- naics|psc|agency
    naics      TEXT,
    psc        TEXT,
    agency     TEXT,
    summary    TEXT NOT NULL,                 -- JSON: winners, top awards, competition signal
    fetched_at TEXT NOT NULL                  -- UTC 'YYYY-MM-DD HH:MM:SS'
);

CREATE TABLE IF NOT EXISTS attachments (      -- text read from a posting's attached files (attachments.py)
    url          TEXT PRIMARY KEY,                -- the SAM.gov link for the file
    notice_id    TEXT NOT NULL,
    file_name    TEXT,
    content_type TEXT,
    size_bytes   INTEGER,
    pages        INTEGER,
    text         TEXT,
    status       TEXT NOT NULL,                   -- read / scanned / too_big / unsupported / failed
    error        TEXT,
    fetched_at   TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_attachments_notice ON attachments(notice_id);

CREATE TABLE IF NOT EXISTS posting_questions (  -- "Ask" tab: questions about a posting and Claude's answers (qa.py)
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_id      TEXT NOT NULL,
    question       TEXT NOT NULL,
    result         TEXT NOT NULL,                 -- JSON: answer, found, quotes (each checked against the text)
    model          TEXT,
    prompt_version TEXT,
    input_tokens   INTEGER,
    output_tokens  INTEGER,
    cost_usd       REAL,
    created_at     TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_questions_notice ON posting_questions(notice_id);

CREATE TABLE IF NOT EXISTS forecasts (        -- planned purchases from imported spreadsheets (forecasts.py)
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    row_key        TEXT UNIQUE NOT NULL,
    source_file    TEXT,
    ref            TEXT,
    agency         TEXT,
    office         TEXT,
    title          TEXT NOT NULL,
    description    TEXT,
    naics          TEXT,
    psc            TEXT,
    value_text     TEXT,
    value_low      REAL,
    value_high     REAL,
    award_date     TEXT,
    set_aside      TEXT,
    set_aside_code TEXT,
    contract_type  TEXT,
    place          TEXT,
    contact        TEXT,
    raw            TEXT,
    imported_at    TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at     TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS bid_outcomes (     -- what happened to each bid (outcomes.py)
    company_id    INTEGER NOT NULL,
    notice_id     TEXT    NOT NULL,
    outcome       TEXT    NOT NULL CHECK (outcome IN ('Won', 'Lost', 'No bid')),
    reason        TEXT,
    our_price     REAL,
    winning_price REAL,
    winner        TEXT,
    notes         TEXT,
    decided_at    TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (company_id, notice_id)
);

CREATE TABLE IF NOT EXISTS compliance_status (  -- your progress on each compliance matrix item (compliance.py)
    company_id INTEGER NOT NULL,
    notice_id  TEXT    NOT NULL,
    item_key   TEXT    NOT NULL,                -- stable ID from the item's quoted text, survives a rebuild
    status     TEXT    NOT NULL DEFAULT 'Not started',  -- Not started / Drafting / Done / N/A
    owner      TEXT,
    notes      TEXT,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (company_id, notice_id, item_key)
);

CREATE TABLE IF NOT EXISTS app_feedback (     -- notes from the "Send feedback" button, kept on this computer
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    page TEXT,
    text TEXT NOT NULL,
    at   TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS checklist_ticks (  -- requirement checklist items you've ticked off
    company_id INTEGER NOT NULL,
    notice_id  TEXT    NOT NULL,
    item_key   TEXT    NOT NULL,              -- short hash of the item text
    done       INTEGER NOT NULL DEFAULT 1,
    at         TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (company_id, notice_id, item_key)
);
"""

# (table, column, type) added after v1.
NEW_COLUMNS = [
    ("opportunities", "solicitation_key", "TEXT"),
    ("opportunities", "is_latest", "INTEGER DEFAULT 1"),   # 0 = an older version of an amended posting
    ("opportunities", "deadline_utc", "TEXT"),             # response deadline as 'YYYY-MM-DD HH:MM:SS' UTC
    ("opportunities", "psc_code", "TEXT"),                 # product/service code (classificationCode)
    ("pull_log", "updated_records", "INTEGER"),
    ("pull_log", "errors", "TEXT"),
    # Step 3: richer company profile (lists are comma-separated, like the v1 columns)
    ("companies", "primary_naics", "TEXT"),
    ("companies", "psc_codes", "TEXT"),
    ("companies", "processes", "TEXT"),         # machines/processes: CNC, welding, composites...
    ("companies", "quality_certs", "TEXT"),     # ISO 9001, AS9100, ITAR registration, CMMC level
    ("companies", "has_clearance", "INTEGER"),  # 1 = has a facility/personnel security clearance
    ("companies", "exclude_words", "TEXT"),     # "never show me" words
    ("companies", "exclude_agencies", "TEXT"),  # "never show me" agencies
    # Step 3: explainable score details
    ("matches", "breakdown", "TEXT"),           # JSON: points per part, ups, downs
    ("matches", "eligible", "INTEGER DEFAULT 1"),
    ("matches", "ineligible_reason", "TEXT"),
    ("matches", "hidden_reason", "TEXT"),       # set when a "never show me" rule matched
    # Step 4: pipeline extras
    ("pipeline", "due_date", "TEXT"),           # your own internal due date (YYYY-MM-DD)
    ("pipeline", "owner", "TEXT"),              # who on the team owns it (free text)
]

NEW_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_opp_deadline ON opportunities(deadline_utc);
CREATE INDEX IF NOT EXISTS idx_opp_psc      ON opportunities(psc_code);
CREATE INDEX IF NOT EXISTS idx_opp_solkey   ON opportunities(solicitation_key);
CREATE INDEX IF NOT EXISTS idx_opp_solnum   ON opportunities(solicitation_number);
CREATE INDEX IF NOT EXISTS idx_match_score  ON matches(company_id, fit_score);
"""


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def columns(conn, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def add_column(conn, table: str, column: str, decl: str) -> bool:
    """Add a column if it isn't there yet. Returns True if it was added just now."""
    if column in columns(conn, table):
        return False
    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
    return True


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA)
        conn.executescript(SCHEMA_V2)
        added = [col for table, col, decl in NEW_COLUMNS if add_column(conn, table, col, decl)]
        conn.executescript(NEW_INDEXES)
        if added:
            # Fill the new columns for postings saved before they existed (runs once).
            from history import backfill
            backfill(conn)


if __name__ == "__main__":
    init_db()
    print(f"Database ready at {DB_PATH}")
