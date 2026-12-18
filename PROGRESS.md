# Overnight build progress

Started 2026-12-18 01:58 (EST). Branch `overnight-build`. Prompt: `OVERNIGHT_PROMPT.md`.

## Steps

| Step | Status |
|---|---|
| 1. Safety net (fixtures, tests, smoke test) | done (42 tests) |
| 2. Solid data (notice types, amendment history, closed, codes, clean.py, users) | done |
| 3. Profile + explainable fit score | done |
| 4. Professional screens + design review | done |
| 5. AI features (Haiku, cap) | done (108 tests) |
| 6. Past awards (USAspending) | done (123 tests) |
| 7. Daily digest | done (132 tests) |
| 8. Launch prep (daily_run, README, CLAUDE.md, DEPLOY.md) | done (137 tests) |
| MORNING_REPORT.md | written 03:05, updated 03:15 |
| Later: .ics export, 90+ alert, APEX link, feedback button | done (140 tests) |
| Later: score accuracy test on hand labels | done (142 tests; 23/23 agree) |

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
- Today's Matches is now the dashboard (top 5 + "See all matches" link into All Postings with ?view=matches). The old full list lives on All Postings, which keeps the v1 table as a "Table" toggle.
- Filters live in the sidebar under the page nav (st.sidebar inside the page). Real instant filtering/sticky panels are Next.js items.
- app.py wraps page.run() in a last-resort try/except that logs to logs/app.log and shows a friendly message; the smoke test treats that message as a failure so errors can't hide.
- Last visit is stored in app_state when a browser session starts; New/Updated badges compare first_seen_at/updated_at with it. updated_at now only changes when the raw SAM record actually changed.
- Pipeline got due_date and owner columns; status changes show a toast.
- Empty solicitation numbers ("") are common on Special Notices; they are never used to link amendments.
- Step 5: new module `ai_briefs.py` (Haiku batch) next to the existing `ai.py` (Opus "Summarize with Claude" button, unchanged except its error handling moved into a shared `api_errors()` helper). Opus summaries stay in opportunities.ai_summary/key_facts and show as "Detailed summary".
- `ai_results` is keyed by notice + kind + model + prompt version, plus company_id (the brief judges fit against a profile, so a different company needs its own; checklists use 0).
- Two kinds: "brief" (3-5 summary lines, 6 key facts, bid/no-bid + confidence + one reason per checklist factor) and "checklist" (only when a description is saved). One call each; a posting with no description costs one call.
- Spend cap checks the worst case (prompt length / 3 + 1,500 input tokens, plus max_tokens output) before every call, so a run can't go over. Declined/cut-off calls still count toward spend (they are billed).
- An API error (bad key, no credits, network) stops the whole run instead of failing 50 times.
- Fallback param is only sent for models that support it (Opus/Sonnet 5.5, Fable); never on Haiku. Model is the `AI_MODEL` setting.
- Descriptions over 40,000 characters are cut for briefs (cost control); none of tonight's were that long.
- "Get a bid / no-bid" button on the posting page runs one brief from saved data only (no SAM call). Cards show "AI: Bid/Maybe/No bid" when there's no Opus verdict.
- Step 6: `awards.py` looks up contracts (types A-D) from the last 3 years with the posting's NAICS (PSC if no NAICS) at the same top-level agency, largest first, 100 per lookup (1 call). Agency names map to USAspending's through data/toptier_agencies.csv (saved from 1 call). Unknown agency -> no agency filter.
- Competition signal from those awards: none found / one company dominates (one winner, or >50% of the money) / a few repeat winners (<8 winners, no more pages) / spread across many winners. Shown as a badge in the Award history tab and as a "Past awards" fact on the rail (only when already looked up; the page never calls the API on its own).
- Lookups only run when you click "Look up past awards" (or the daily job prefetch in Step 8). Cached 14 days (AWARDS_CACHE_DAYS); daily limit 40 (USASPENDING_DAILY_CALL_LIMIT), counted in api_calls.
- Step 7: `digest.py` builds the digest (up to 10 new matches scoring 50+, open/eligible/not hidden, first seen since the last digest but at most 1 day back for daily or 7 for weekly; pipeline items Interested/Pending/Bidding closing in 7 days; saved searches with "in digest" on). HTML uses tables + inline styles for email apps. Saved to outbox/digest-YYYY-MM-DD.html (gitignored).
- Sending: Resend or SendGrid via plain HTTPS, only when a key AND DIGEST_TO are in .env. Neither is set tonight, so nothing can send. Daily = once a day; weekly = Mondays or after 7 days. Frequency, on/off and last-built time live in app_state.
- Unsubscribe is a placeholder: the link opens /digest?unsubscribe=1, which turns the digest off for this install. Real per-person unsubscribe needs user accounts.
- New "Email Digest" page under Business development with on/off, daily/weekly, live preview (iframe), save to outbox, and saved copies.
- Step 8: daily_run.py is now six steps (pull, score, descriptions for top matches, AI briefs, award prefetch, digest), each wrapped so a failure prints FAILED and the next step still runs. Same command and same run_daily.bat.
- `--summaries` (Opus detailed summaries) now defaults to 0 and only runs on postings whose text is already saved, so the batch never triggers a SAM description fetch (section 4). Quick Haiku briefs always run (AI_BRIEFS_PER_RUN=25).
- `--backfill` pulls 90 days with max pages = today's remaining SAM calls minus DESCRIPTIONS_PER_RUN (at least 1); the guard still stops it at the limit. A partial backfill gets the newest postings; run it on a few days for full coverage.
- Checked steps 2, 4, 5, 6 for real on the workspace DB (03:08): 2,194 scored, 26 briefs already cached (0 AI calls), 5 award lookups, digest saved to outbox/. Steps 1 and 3 were not run for real (they need SAM.gov calls); they're covered by tests with fakes.
- CSV export and the usage counter were done in Step 4 (export.py, state.count/usage_summary).
- README rewritten (pitch, screenshots placeholder, Mermaid diagram, scoring, run, settings, data sources, roadmap); CLAUDE.md and DEPLOY.md added; .env.example lists every new setting.
- Later items: .ics files are built by hand (RFC 5545: CRLF lines, 75-char folding, escaped commas/semicolons), 1-hour events at the deadline with a 1-day reminder, no new dependency. 90+ = "excellent fit" banner on the dashboard and first in the digest subject. Feedback notes go to a new app_feedback table (local only, nothing sent).
- Known nit: Haiku sometimes writes filler lines like "Quantity is not stated." Fix later with a prompt tweak (bump to brief-v2; that re-briefs postings once).

## Score weights (Step 3)

Six parts add to 100: NAICS 30, PSC 15, keywords+processes 25, set-aside 15 (open competition 8), location 10, time left 5.
Neutral credit when there's nothing to compare: unknown NAICS 8, no PSC on either side 5, no location 5, no deadline 3.
Adjustments: maker boost up to +10 (product PSC +3, DoD buyer +2, NSN +2, drawings +2, qty <= 100 +1; makers only);
requirements: clearance -10, each missing quality cert -5 (max -10), size outside min/max -5; feedback -10..+10.
Caps kept from v1: deadline passed 0, not eligible 15, no NAICS/PSC/keyword fit 20, sole-source 25.

## SAM calls used

0

## USAspending calls used

23 so far
- 11 in Step 2 (reference data: NAICS search by vowel x5 + 1 probe, PSC tree x1, 4 refetches to cache per-letter files)
- 2 in Step 6 probes (toptier agency list, one award search saved as tests/fixtures/awards_541511_va.json)
- 5 in Step 6 real prefetch for the top matches (all returned results; agency filter confirmed working)
- 5 in Step 8 real daily-job check (award prefetch step)

## AI spend

- Step 5 real run (02:47): `python ai_briefs.py --top 50 --cap 2.00` with claude-haiku-5-5 -> 50 briefs + 2 checklists, 52 calls, **$0.0252** total (about 2,000 input / 550 output tokens per brief). 0 refusals, 0 cut off.
- Results: brief recommendations spread across Bid / Maybe / No bid; checked several by hand (sole-source notices -> No bid, brand-name resale -> No bid with the reseller requirement called out).

## Design review notes

Checked each page on port 8766 at 1280 px and 375 px (mobile preset):
- Today's Matches (dashboard): first pass had oversized "Closing this week" titles and truncated pipeline tiles ("Int...") -> smaller mini-list style and HTML count boxes. Phone: four metric tiles stacked into tall rows -> HTML tile grid, 4-up desktop / 2-up phone. Card score badge wrapped onto its own line -> flex-basis fix.
- All Postings: filter rail, chips (removal tested by clicking "Fit 50+ x"), results header, compact rows, Load more. Header row vertical alignment fixed.
- Search: highlighted words (<mark>), saved-search popover; covered by an AppTest.
- Posting page: two columns with tabs; agency read "Veterans Affairs, Department of" -> cleaned; deadline repeated "34 days left" -> date only. Phone: rail landed below all tabs -> wrap-reverse so score, countdown and Open on SAM.gov come first; key facts 2-up.
- Pipeline: board with counts, pinned Closing this week, owner/due date on cards; 6 tiles go 2-up on phones.
- Market Map: kept as is, tiles switched to the shared tile grid; checked on phone.
- Company Profile: tabs on phone fit with horizontal scroll; NAICS picker typing "machine" shows "332710 Machine Shops" first.
- Empty states: dashboard/pipeline/list pages have friendly messages with a link to the next step (covered by empty-database smoke tests).
- Gotcha: the running Streamlit server doesn't always reload edited shared modules (ui.py); restart the preview after CSS changes.
