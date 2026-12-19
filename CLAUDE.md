# CLAUDE.md

Notes for future Claude Code sessions working on this repository.

## What this is

Contract Finder: a Streamlit + SQLite web app for a small business owner. It pulls federal contract
postings from SAM.gov every day, scores them against a company profile (0-100, with reasons), writes AI
briefs with Claude Haiku, shows past awards from USAspending, tracks a bid pipeline, and builds an email
digest. The owner is new to coding: keep code simple, commented on the *why*, and the UI in plain words.

## File map

- `app.py`: navigation, logging, last-visit tracking, a last-resort error catcher around every page.
- `views/`: one file per page: `matches.py` (dashboard), `market.py`, `postings.py`, `search.py`, `detail.py`
  (posting page, hidden from nav), `pipeline_board.py`, `recompetes.py`, `competitors.py` (`?name=` opens a
  company profile), `forecasts.py`, `digest.py`, `profile.py`, `how_scoring.py`, `about.py`.
- `ui.py` (CSS, cards, badges, deadline pills, quick actions), `list_ui.py` (filter rail, chips, result lists).
- `db.py`: schema. `SCHEMA` is v1 (never edit it); `SCHEMA_V2` and `NEW_COLUMNS` hold every later addition.
- `sam_pull.py` (SAM.gov API, call guard via `api_calls`), `history.py` (amendments, solicitation keys).
- `scoring.py` (`explain()` gives parts/ups/downs/caps), `feedback.py` (learned nudges from clicks).
- `attachments.py` (download attachments, PDF/DOCX text via pypdf/zipfile, `attachments` table; downloads go to
  SAM.gov's public file links, not the keyed API, so they're outside the SAM call guard with their own daily limit).
- `ai_briefs.py` (Haiku briefs + checklists from the posting and attachment text, `ai_results` cache keyed by
  prompt version + files read, spend cap), `ai.py` (Opus detailed summary
  button, shared `api_errors()`).
- `qa.py` (Ask tab: Haiku answers from description + attachments, quotes verified against the text,
  `posting_questions` table, shares the daily `AI_SPEND_CAP_USD`).
- `compliance.py` (compliance matrix: Haiku reads description + attachments in up to `MAX_PARTS` parts, items
  keep exact quotes checked with `qa.check_quotes`, saved in `ai_results` kind `compliance`; your status/owner/notes
  in `compliance_status` keyed by a hash of the quote so they survive a rebuild; `workbook()` uses
  `export.xlsx`, a standard-library Excel writer). Posting page "Compliance" tab.
- `competitors.py` / `competitors_ui.py` (likely incumbent from contract numbers named in the posting, exact
  lookup, contracts then IDVs, or a scored match on title words/office/end date/state; who wins similar work;
  top companies in your NAICS via USAspending's spending-by-recipient search; company profiles). All calls go
  through `awards.post` (daily limit), cached a week in `award_cache` with `competition|`, `market|`, `company|`
  keys. Posting page "Competition" tab (agency-wide award history sits below it).
- `forecasts.py` (`forecasts` table; reads CSV and .xlsx with the standard library, guesses columns by
  header words, scores rows with `scoring.explain` as posting-shaped dicts, matches to postings by NAICS + title
  words). Page: `views/forecasts.py`. No live forecast API: the owner uploads files.
- `outcomes.py` (`bid_outcomes` table: Won/Lost/No bid with reason, prices, winner; `track_record()` for the
  Pipeline page; wins weigh `WIN_WEIGHT`=3 in `feedback.learned_weights`).
- `alerts.py` (tracked-posting changes from `notice_history` joined to the pipeline, seen marker in `app_state`;
  contracts ending soon via 3 size-banded USAspending calls through `awards.post()`, cached weekly in
  `award_cache`). Page: `views/recompetes.py`. Tests block real HTTP in `conftest.py`.
- `awards.py` / `awards_ui.py` (USAspending past awards, `award_cache`), `digest.py` (email digest, outbox).
- `listing.py` (Filters -> SQL), `queries.py` (shared open/latest/biddable SQL), `codes.py` (NAICS/PSC names
  from `data/*.csv`), `clean.py` (text clean-up), `company.py`, `pipeline.py`, `state.py`, `export.py`.
- `daily_run.py` + `run_daily.bat`: the 7:00 AM job (pull -> score -> descriptions -> attachments -> AI briefs +
  compliance matrices for pipeline postings -> awards + competition for pipeline postings -> digest).
- `tests/`: pytest; `conftest.py` gives every test a fresh temp DB via `CONTRACT_FINDER_DB`.

## Run and test

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.port 8765      # the owner's live port
python -m pytest -q                                     # must pass before every commit
python daily_run.py --console                           # the daily job, printed to the screen
```

Page smoke tests run pages through `app.py` (`AppTest.from_file("app.py")`, then `switch_page`), because a
page run alone can't resolve `st.page_link`. Set `at.query_params["id"]` before opening `views/detail.py`.
After editing shared modules (`ui.py`), restart the Streamlit server; it doesn't always reload them.

## Rules (keep these)

1. Git: commit working features with clear messages. Never commit `.env`, keys or `*.db`. Never push, force,
   rebase, `reset --hard`, `git clean`, or delete branches without the owner asking.
2. Extend, don't rewrite working features. Don't rename `daily_run.py`, `run_daily.bat`, page files, or
   existing tables/columns.
3. SAM.gov calls are scarce (about 10/day on the owner's key; the daily job needs about 3). Every call goes
   through the guard in `sam_pull.http_get`. Tests never call SAM.gov.
4. Claude API: batch work uses `claude-haiku-5-5` (setting `AI_MODEL`) with `output_config.effort="low"` and
   structured output. Cache every result in `ai_results`. Respect `AI_SPEND_CAP_USD`. Haiku has no server-side
   refusal fallback: never send `fallbacks` or the fallback beta header to Haiku. On `refusal`/`max_tokens`,
   save nothing. AI output is always labeled AI-written with a link to the source.
5. No real company data: test companies only (e.g. "Harbor Precision Machining (test)"). "Sample IT Co" is
   company 1 in the owner's database.
6. Database changes are additive and safe to re-run, inside `init_db()`: `CREATE ... IF NOT EXISTS` and
   `add_column` only. `tests/test_data.py` upgrades a v1 database and a copy of the real one.
7. Tests are the gate; they use fixtures and fakes for SAM.gov, Anthropic and USAspending.
8. Few dependencies (streamlit, plotly, anthropic, pypdf, pytest). HTTP uses `urllib`.
9. Don't deploy, create accounts, send emails or post anything without the owner asking.
10. Friendly errors: no stack traces in the UI; details go to `logs/app.log` (site) or `logs/daily.log` (job).

## Current status (2026-12-19)

Steps 1-8 of `OVERNIGHT_PROMPT.md` are done on branch `overnight-build` (see `PROGRESS.md` and
`MORNING_REPORT.md`). Branch `improvements` added: attachment reading, Ask a posting, tracked-posting alerts
+ Contracts Ending Soon, win/loss tracking, and Agency Forecasts import (merged to main). Branch `bid-intel`
added the Competition tab + Competitors page and the Compliance matrix. Not done / later: Entity API UEI fill,
real per-user unsubscribe (needs accounts), and a Next.js front end for drag-and-drop
and instant filtering.
