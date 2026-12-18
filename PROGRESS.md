# Overnight build progress

Started 2026-12-18 01:58 (EST). Branch `overnight-build`. Prompt: `OVERNIGHT_PROMPT.md`.

## Steps

| Step | Status |
|---|---|
| 1. Safety net (fixtures, tests, smoke test) | done (42 tests) |
| 2. Solid data (notice types, amendment history, closed, codes, clean.py, users) | in progress |
| 3. Profile + explainable fit score | todo |
| 4. Professional screens + design review | todo |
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
- Empty solicitation numbers ("") are common on Special Notices; they are never used to link amendments.

## SAM calls used

0

## USAspending calls used

0

## AI spend

$0.00

## Design review notes

(filled in during Step 4)
