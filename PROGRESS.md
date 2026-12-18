# Overnight build progress

Started 2026-12-18 01:58 (EST). Branch `overnight-build`. Prompt: `OVERNIGHT_PROMPT.md`.

## Steps

| Step | Status |
|---|---|
| 1. Safety net (fixtures, tests, smoke test) | done (42 tests) |
| 2. Solid data (notice types, amendment history, closed, codes, clean.py, users) | done |
| 3. Profile + explainable fit score | done |
| 4. Professional screens + design review | in progress |
| 5. AI features (Haiku, cap) | todo |
| 6. Past awards (USAspending) | todo |
| 7. Daily digest | todo |
| 8. Launch prep (daily_run, README, CLAUDE.md, DEPLOY.md) | todo |
| MORNING_REPORT.md | todo |

## Decisions

- Fixtures are built by `tests/build_fixtures.py` from the copied database (0 API calls), so they can be rebuilt the same way later.
- The database has no Award or Justification notices yet (the old pull skipped them). Two fixture records of those types are copies of real postings with `type` changed and `"_synthetic": true` added, so tests can cover them.
- Tests use a fresh temp database per test via the `CONTRACT_FINDER_DB` env var (added to db.py); default path is unchanged.
- Moved the upsert loop out of `pull()` into `sam_pull.save_records()` so tests load fixtures exactly the way a real pull does.
- Amendments link by "solicitation key" = solicitation number (spaces removed, upper case) + top-level agency. Numbers under 4 characters or N/A/TBD don't link.
- Newest version = latest posted date; same-day ties go to the later stage (Presolicitation < Solicitation < Award), then insert order.
- On upgrade, history for already-saved linked postings is rebuilt by comparing versions in posted order (changed_at = the newer version's posted date).
- "Closed" = active is "No" or deadline passed. Stored deadline also as `deadline_utc` text so SQL can compare against datetime('now').
- SAM call guard counts every attempt in `api_calls` (service='sam'), local-day based, default limit 8 (`SAM_DAILY_CALL_LIMIT`).
- A failed pull writes a pull_log row with `fetched` NULL and the error text, so the catch-up logic in daily_run.py still re-pulls those days.
- NAICS names: USAspending only has 2/4/6-digit levels, so 3- and 5-digit codes show the code alone. PSC names come in ALL CAPS and are title-cased for display.
- Kept `nice_case` importable from ui.py (re-export) so nothing that imported it breaks.
- v1's naics_points/keyword_points are kept and scaled (x30/40, x25/30) so v1 behaviour and tests stay meaningful.
- The primary NAICS always counts as one of the company's codes.
- Score details are stored in new `matches` columns (breakdown JSON, eligible, ineligible_reason, hidden_reason); the v1 `reasons` list is still written so older code keeps working.
- Feedback learning: title words +-1 and buying office +-2 per click, nudges under 2 points ignored, cap +-10. Saving to the pipeline counts as Interested. Rescoring all 2,194 postings takes ~0.25s, so clicks can rescore right away.
- "Never show me" postings are still scored but hidden from Matches (hidden_reason says why).
- Profile page rebuilt as a guided 4-step setup (first run) plus a 4-tab editor sharing the same fields; NAICS/PSC pickers are searchable multiselects over the data/ CSVs.
- Empty solicitation numbers ("") are common on Special Notices; they are never used to link amendments.

## Score weights (Step 3)

Six parts add to 100: NAICS 30, PSC 15, keywords+processes 25, set-aside 15 (open competition 8), location 10, time left 5.
Neutral credit when there's nothing to compare: unknown NAICS 8, no PSC on either side 5, no location 5, no deadline 3.
Adjustments: maker boost up to +10 (product PSC +3, DoD buyer +2, NSN +2, drawings +2, qty <= 100 +1; makers only);
requirements: clearance -10, each missing quality cert -5 (max -10), size outside min/max -5; feedback -10..+10.
Caps kept from v1: deadline passed 0, not eligible 15, no NAICS/PSC/keyword fit 20, sole-source 25.

## SAM calls used

0

## USAspending calls used

11 (Step 2 reference data: NAICS search by vowel x5 + 1 probe, PSC tree x1, 4 refetches to cache per-letter files)

## AI spend

$0.00

## Design review notes

(filled in during Step 4)
