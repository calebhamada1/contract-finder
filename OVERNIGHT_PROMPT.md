# Overnight build prompt: Contract Finder

You are working alone overnight on my Government Contract Finder. I'm asleep and can't answer questions. Make sensible decisions yourself, write them down, and keep going. Never stop to ask, and never end your turn to give a status update: nobody is reading until morning. Work through as much of this as you can, in the order below.

---

## 0. Where you are, and what you must not touch

- **Your workspace:** `C:\Users\caleb\Downloads\Contract Finder overnight`. It is a git worktree on branch **`overnight-build`**, made from `main`. Do all work here.
- **Off limits: `C:\Users\caleb\Downloads\Contract Finder` (no "overnight").** That is the live site. A Windows scheduled task ("Contract Finder daily pull") runs `daily_run.py` from that folder at 7:00 AM using the real database. Don't edit, run, delete or commit anything there, and don't touch the scheduled task. Keeping the live site stable is why you have your own folder.
- **Your database** `contract_finder.db` in your workspace is a **copy** of the real one: 2,194 real SAM.gov postings with their full raw JSON. Use it freely. Code that changes the database layout must still work on the real database later (rule 6).
- **Your `.env`** is a copy with `SAM_API_KEY` and `ANTHROPIC_API_KEY`. Never print, log, echo or copy these values anywhere.
- **Python:** use the normal `python` command (3.14). streamlit, plotly, anthropic and pytest are already installed. No virtual environment for tonight.
- **Preview server:** if you open the site in the browser, use the launch config **`contract-finder-overnight`** (port 8766). Port 8765 is the live site; leave it alone.

## 1. Keep going all night: the progress file

1. **First thing:** read `PROGRESS.md` in your workspace if it exists. If it does, you're resuming after a restart or a summarized context: continue from where it says. If it doesn't, create it.
2. Keep `PROGRESS.md` current. List each step as done, in progress or todo, plus a **Decisions** section (what you chose and why, one line each) and a **SAM calls used** / **AI spend** tally.
3. After each working step: run the tests, commit, update `PROGRESS.md`, and **start the next step right away**.
4. If your context gets summarized, re-read this prompt and `PROGRESS.md` before doing anything else.
5. **Stuck?** After 3 real attempts at a problem, leave a clear `# TODO(overnight): ...` comment, note it in `PROGRESS.md`, and move on. Never sit on one problem for more than about 30 minutes.
6. **Clock:** check the time with `date` now and then. At **6:30 AM**, stop starting new features, finish or back out what's in progress, and write `MORNING_REPORT.md` (section 7). Commit it by 7:00 AM.

## 2. Ground rules

1. **Git:** work only on `overnight-build`. Commit after every working feature, with a clear message. Never commit `.env`, keys or `*.db` files (`.gitignore` already blocks them; check `git status` before each commit). **Never** push, merge into main, force anything, rebase, `git reset --hard`, `git clean`, or delete branches. If a change goes badly, fix it forward or `git revert` your own commit.
2. **Never delete or rewrite working features.** Extend what exists. Before replacing any function or file, make sure everything it did still works (tests + a quick page check). Don't rename `daily_run.py`, `run_daily.bat`, page files, or the tables and columns that exist now.
3. **SAM.gov limit:** my key may be capped at about 10 calls a day, and the 7:00 AM job needs about 3 of them. **You may make at most 3 real SAM.gov calls tonight, and you probably need 0.** Build fixtures from the database (section 4, step 1). Log every real call in `PROGRESS.md`. Each description fetch is one call and takes about 60 seconds.
4. **Claude API cost:** use **`claude-haiku-5-5`** for batch work. Cache every result in the database so nothing is paid for twice. Add a hard spend cap (`AI_SPEND_CAP_USD`, default 2.00 per run) that stops AI calls once reached. **Tonight: at most 50 postings.** Haiku 5.5 costs $0.10 per million input tokens and $0.50 per million output, so 50 postings should cost a few cents. Track real spend from `response.usage`.
5. **No real company data.** Test companies only, all made up (e.g. "Harbor Precision Machining (test)"). Never use Saronic, Anduril or any employer's data.
6. **Database changes are additive and safe to re-run.** Only `CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, and adding columns after checking they don't exist yet. All of it runs inside `init_db()`. Never drop, rename or retype a column or table. Write a test that builds a database with today's schema (save it as `tests/fixtures/schema_v1.sql`, copied from `db.py` as it is now), adds a few rows, runs `init_db()`, and checks the rows survive. Running it a second time must be harmless.
7. **Tests are the gate.** Use pytest in `tests/`. Before every commit run `python -m pytest -q`; never commit failing tests. Tests must never call SAM.gov, Anthropic or USAspending: use fixtures and fakes. Include a **page smoke test** that runs every page with `streamlit.testing.v1.AppTest` against a temporary test database and fails if any page raises an exception. **Run pages through `app.py`, not on their own**: `at = AppTest.from_file("app.py"); at.run(); at.switch_page("views/pipeline_board.py").run()`. A page run alone can't find the other pages, so its `st.page_link` calls fail even though the real site is fine. Don't "fix" working links because of that. (For the posting page, set `at.query_params["id"]` first.) This method was checked before the night started: all 7 pages pass.
8. **Dependencies:** keep them few and well known. Add anything new to `requirements.txt`. Don't install system-wide tools or change Windows settings.
9. **Don't:** deploy, create accounts, send emails, post anything, start other Claude sessions, or edit files outside your workspace.
10. **Write for a beginner.** I'm new to coding and must be able to explain this to an interviewer. Simple, readable code with short comments on the *why*. Plain words in the UI.
11. **Friendly errors.** Users never see a stack trace. Catch errors, show a plain message, and log the details to `logs/`.

## 3. What already exists (extend it, don't rebuild it)

A full v1 works today. Read these files before changing anything:

| File | What it does |
|---|---|
| `db.py` | SQLite schema + `init_db()`. Tables: companies, opportunities (full `raw_json` kept), matches (fit_score + reasons JSON), pipeline (7 statuses), pipeline_events, pull_log |
| `config.py` | Loads `.env` |
| `sam_pull.py` | `pull()` fetches from the SAM.gov v2 search API (paged), upserts by notice ID, then rescores. `fetch_description()`. Raises `SamError`, never `sys.exit` |
| `company.py` | One shared profile (`PROFILE_ID = 1`): NAICS, keywords, certifications → set-aside codes, states |
| `scoring.py` | 0–100 score with plain-English reasons. NAICS ≤40, keywords ≤30, set-aside ≤20, location ≤10. Caps: ineligible set-aside → 15, no NAICS/keyword fit → 20, sole-source wording → 25, deadline passed → 0 |
| `pipeline.py` | Pipeline statuses, history, notes |
| `ai.py` | Claude summary + verdict with structured output, saved in `opportunities.ai_summary` / `key_facts`. Uses `claude-opus-5-5` today |
| `daily_run.py` + `run_daily.bat` | The 7:00 AM job: pull → score → summarize the top 5. Logs to `logs/daily.log` |
| `ui.py` | **The design system**: CSS, `page_header()`, `render_card()`, deadline pill, reason chips, formatting helpers. Reuse it on every page |
| `.streamlit/config.toml`, `assets/` | Theme (blue `#257de0`, Inter font) and logo. **Keep the look**: clean, light, one accent color |
| `app.py` | Navigation: Explore (Today's Matches, **Market Map**, All Postings, Search), Business development (Pipeline), Settings (Company Profile), plus the hidden Posting page |
| `views/market.py` | US state heat map (clickable), plus Agencies, Industries and Trends tabs. **Keep it**; I like it |

Facts about the data you can rely on:
- SAM gives each amendment **its own notice ID with the same solicitation number**. 18 solicitation numbers in the database already have more than one notice ID.
- `raw_json` holds `classificationCode` (PSC) on 2,115 postings, `resourceLinks` (attachments) on 842, plus `pointOfContact`, `placeOfPerformance`, `typeOfSetAsideDescription` and `fullParentPathName`.
- Only 2 postings have a downloaded description so far. Descriptions cost 1 SAM call each.
- The raw JSON contains no API keys (checked), so fixtures built from it are safe to commit.

## 4. Decisions already made (don't revisit them)

- **Batch AI uses Haiku 5.5** (`claude-haiku-5-5`, `output_config.effort` = `"low"`, structured output). Make the model a setting. Keep existing Opus summaries; record which model wrote each result. Haiku has **no server-side refusal fallback**, so don't send the `fallbacks` parameter or the fallback beta header on Haiku calls. On `stop_reason == "refusal"` or `"max_tokens"`, save nothing, log it and skip that posting.
- **AI runs in the daily job, plus the "Summarize with Claude" button** on the posting page for anything else. A button click is fine; nothing paid runs just because a page loaded.
- **Batch summaries use the data already saved** (title, agency, codes, dates, set-aside, place, contacts, and the description *only if already downloaded*). They never trigger a SAM description fetch.
- **Descriptions are fetched only for the day's top matches**, limited by a setting (`DESCRIPTIONS_PER_RUN`, default 5).
- **Add a SAM call guard to the product:** an `api_calls` table and a setting `SAM_DAILY_CALL_LIMIT` (default 8). `http_get` refuses to call once today's count reaches the limit and raises a friendly `SamError`.
- **Extend `daily_run.py`; don't create `run_daily.py`.** The scheduled task points at `daily_run.py`.
- **Notice types:** pull and label all types, including Award and Justification. Award and Justification notices are **never shown in Matches and never scored for fit**; you can't bid on them. They feed award history later.
- **Not eligible = a badge, not just a low score.** Postings the company can't legally bid on (a set-aside it doesn't hold) get a "Not eligible" badge and a reason, and are hidden from Matches by default (with a "Show not eligible" toggle).
- **Keep the sole-source cap and its warning.**
- **Badge colors:** green = eligible / strong fit, amber = closing soon (under 7 days), gray = closed, red text = due in 3 days or less.
- **The defense-manufacturer boost only applies to companies that make things** (the profile lists product PSCs or manufacturing processes). An IT company never gets a parts-buy boost.
- **Keep "Sample IT Co" as company 1** in the database. Add made-up test companies in tests and fixtures only.

## 5. Build order (finish each step before the next; "done when" means tested and committed)

### Step 1: Safety net
- Create `PROGRESS.md`.
- Build `tests/fixtures/` **from the database, with 0 API calls**:
  - about 80 varied postings' raw JSON (every notice type, with and without PSC, set-asides, amendments sharing a solicitation number, attachments, past deadlines)
  - the 2 saved descriptions
- Add `tests/fixtures/schema_v1.sql`.
- Write tests for what exists today: scoring (including every cap and the sole-source patterns), `to_row` parsing, upsert and dedup, set-aside eligibility, and the page smoke test.
- **Done when** `python -m pytest -q` passes and is committed.

### Step 2: Phase 1, solid data
- Plain-word labels for all notice types. Pull settings include Award and Justification.
- **Amendment history:** link notices by solicitation number (and agency). Store changes in a `notice_history` table (field, old value, new value, when). Lists show only the latest version. The posting page shows "Updated 2 days ago: deadline moved from Jan 5 to Jan 12" and the full history. Re-seeing the same notice ID with changed fields records a change too.
- **Closed postings:** deadline passed or `active` = No → hidden by default everywhere, with a "Show closed" toggle.
- `pull_log` gets columns for updated count and errors. Every pull logs time, new, updated and errors.
- **Codes to words:** NAICS → name, PSC → name, set-aside code → name, as small CSVs in `data/`.
  - Get NAICS and PSC names from a real public source: the free USAspending reference API (no key), e.g. `https://api.usaspending.gov/api/v2/references/naics/` and the PSC filter tree. Fetch once and save the CSVs.
  - Build set-aside names from `typeOfSetAsideDescription` in the data.
  - **Never invent a code name.** If a name can't be found, show the code alone.
- **Cleaning:** one `clean.py` module for agency names (title case that keeps "of/the" small; "Veterans Affairs, Department of" → "Department of Veterans Affairs"), states, and dollar amounts found in text. Move the existing helpers there from `ui.py` and `views/market.py` without changing their output.
- Add a `users` table (id, company_id, name, email, created_at). It's unused in v1 and is there so company accounts can come later.
- **Done when** each item has tests and the pages still pass the smoke test.

### Step 3: Phase 2, profile and explainable fit score
- **Profile fields:**
  - primary + other NAICS
  - PSC codes
  - capability keywords
  - set-asides (Small Business, 8(a), HUBZone, WOSB/EDWOSB, SDVOSB)
  - states
  - contract size
  - machines/processes (CNC, welding, composites, etc.)
  - certifications (ISO 9001, AS9100, ITAR registration, CMMC level)
  - clearance yes/no
  - "never show me" words and agencies
- **Score 0–100** from visible parts: NAICS, PSC, keywords, set-aside, location, time left. Pick sensible weights and write them in `PROGRESS.md` and on the "How the score works" page. Show what raised the score **and** what lowered it ("8(a) only, and you're not 8(a)"). Keep the existing caps.
- **Not-eligible blocks** as decided in section 4.
- **Defense-manufacturer boost** (makers only):
  - product PSCs (groups 10–99)
  - DoD buyers
  - NSN part numbers in the text (pattern `####-##-###-####`)
  - drawings mentioned or attached
  - small quantities
  - add a note that many parts buys also appear on DLA DIBBS
- **"Not for me" and "Interested"** clicks nudge future scores through simple keyword/agency weights, capped at ±10 points, with a visible reason ("You passed on similar postings").
- Scoring runs in the pull job and when the profile is saved, never on page load.
- **Done when** scoring tests cover each part, including an IT test company and a machine-shop test company getting sensible, different results on the same fixtures.

### Step 4: Phase 3, screens that feel professional
Polish the existing pages with `ui.py`; don't start over. **This step matters as much as the data work.** I want the site to look, flow and feel like a polished product (HigherGov, Linear, a good job board), not a student project. Use the patterns those sites share (below), but build our own versions: never copy another site's name, logo, colors, text or exact layout.

**Patterns to use (common across good products):**
1. **One home dashboard** ("Today's Matches" becomes the overview):
   - number tiles at the top
   - your top 5 matches
   - "Closing this week"
   - pipeline counts
   - a small version of the heat map that links to Market Map
   - "12 new since your last visit"

   Someone should understand their day in 5 seconds.
2. **Filter sidebar on list pages:**
   - filters sit in a left rail (`st.sidebar` inside the page) instead of stacked rows above the results
   - the active filters show as removable chips above the results, with "Clear all"
   - a results header: "Showing 1–25 of 312 · Sort by"
3. **Quick actions on every card:** Save, Not for me, Open. One click each, with a `st.toast` confirming it. No page jumps.
4. **"New" and "Updated" badges** on postings that arrived or changed since the user's last visit (store the last-visit time).
5. **Posting page in two columns:**
   - main content on the left: summary, description, attachments, history, in `st.tabs`: Overview · Description · Attachments · History · Award history
   - a right rail with the score, key facts, deadline countdown and the action buttons
   - a "← Back to matches" link at the top
6. **Profile setup as a guided first-run flow:** 3–4 short steps (what you do → codes → certifications → locations). **NAICS and PSC pickers search by name**: typing "machine" shows "332710 Machine Shops". Nobody knows their codes by heart, so this is the biggest usability win. Use the `data/` lookups from Step 2.
7. **Saved searches work like alerts:** each shows a count of new results since last viewed, and can be included in the digest.
8. **Pipeline as a board:** one column per active stage with counts, compact cards, a status picker on each card (real drag-and-drop isn't practical in Streamlit), and "Closing this week" pinned at the top.
9. **Feedback everywhere:** spinners on anything slow, toasts on every action, friendly empty states that say what to do next ("No matches yet. Add keywords to your profile →").
10. **Consistent formatting:** relative times ("posted 2 days ago"), `$1.2M`-style amounts, the same badge colors and spacing on every page, and no ALL-CAPS text from SAM.gov.

**Design review loop (required for every page you touch):**
- open it in the browser on port 8766
- screenshot it at desktop width (about 1280 px) and phone width (375 px)
- fix anything that fails this checklist:
  - nothing cut off, overlapping or wrapping badly
  - the most important thing on the page is the most visible
  - every action gives feedback
  - empty and error states look intentional
  - it matches the other pages

Note in `PROGRESS.md` what you checked.

**Streamlit's limits:** if something on this list can't be done well in Streamlit (true drag-and-drop, sticky panels, instant filtering without reloads), build the best simple version and add the ideal version to a "Needs a custom front end (Next.js)" list in `MORNING_REPORT.md`. Don't spend hours fighting the framework.

**Also do:**
- **Lists:**
  - filters: NAICS, PSC, set-aside, agency, state, notice type, posted date, deadline, score
  - sort: best fit, newest, deadline soonest
  - rows: title, agency, score, set-aside badge, deadline countdown and notice type
  - "Load more" paging and helpful empty states
- **Search:** highlighted matches; saved searches with names (stored in the database).
- **Posting page:**
  - AI summary at the top
  - key facts (value if stated, quantity, place, product/service, deadline, question deadline, set-aside, agency, contracting officer name and email)
  - score with reasons, then the description, attachments, a big "Open on SAM.gov" button, amendment history, Add to pipeline, notes, and "Not for me"
- **Pipeline:** stages, one-click moves, due dates, an owner (text), notes, and a "Closing this week" section.
- **Trust:** a footer on every page ("Data from SAM.gov · last updated <time> · Not a government website"), links back to the official source, a **"How the score works"** page and an **About** page.
- **Speed:** pages only read from the database. Add indexes on deadline, NAICS, PSC, solicitation number and fit score. Aim for under 2 seconds.
- **Mobile:** check at a 375 px width that nothing overflows or breaks.
- **Done when** the smoke test passes, the 10 patterns above are in place (or listed as Next.js items), and every page has passed the design review loop at both widths.

### Step 5: Phase 4, AI features (Haiku, within the cap)
- Store results in an `ai_results` table keyed by notice ID + kind + model + prompt version.
- Generate, per posting:
  - a 3–5 line plain-English summary (what, how many, where, by when)
  - key facts extracted into fields (quantity, delivery date, place, estimated value, contact)
  - **bid/no-bid**: recommendation + confidence + reasons, from a fixed checklist (fit, requirements, competition, cost, risk, time)
  - **requirements checklist** from the description text (certs, forms, past performance, page limits, submission method, every deadline). The user can tick items off. Only when a description is saved; attachments are "Later".
- Label all AI output as AI-written, with a link to the source.
- Run on **at most 50** top postings tonight, within the spend cap.
- **Done when** tests with a fake Anthropic client cover: parsing the result, caching (a second run makes no call), the cap stopping calls, refusal handling. Plus one real run on ≤50 postings.

### Step 6: Phase 5, past awards (USAspending; free, no key)
- For a posting, look up past awards by NAICS/PSC/agency over the last 3 years: winners, amounts, dates.
- Show an "Award history" box on the posting page and a competition signal (how many winners; whether one incumbent dominates).
- Cache results in the database and save fixtures for tests. Keep real calls modest (under about 40 tonight).

### Step 7: Phase 6, daily email digest
- Digest content:
  - top 5–10 new matches (score, one-line summary, deadline, link)
  - pipeline items closing this week
- Render it to `outbox/` as HTML, with a preview page in the app.
- Write sending code for Resend or SendGrid, **off unless a key is in `.env`**. Never send anything tonight.
- Include a daily/weekly choice and an unsubscribe-link placeholder.

### Step 8: Phase 7, launch prep
- Extend `daily_run.py` to run: pull → score → fetch descriptions for the top matches → summarize → digest. Every step has its own error handling, so one failure doesn't stop the rest.
- A 90-day backfill option, off by default, that respects the SAM call guard.
- CSV export of matches and pipeline. A basic local usage counter (page views, saved searches).
- **README rewrite:**
  - one-sentence pitch and the problem
  - screenshots placeholder
  - how it works, with a Mermaid architecture diagram
  - how scoring works, how to run it, data sources, roadmap
- **`CLAUDE.md`** for future Claude Code sessions: what this is, file map, how to run and test, the rules in section 2, and current status.
- **Deploy notes** (`DEPLOY.md`, don't deploy). Streamlit Community Cloud resets the SQLite file on restart and can't run the Windows 7:00 AM job. Lay out the options for persistent storage and scheduled runs.

### Later (only if everything above is done)
SAM.gov Entity API UEI auto-fill; agency forecasts; "ask this posting a question" chat; capability statement / sources-sought draft; score accuracy test on a hand-labeled set; instant alert for scores over 90; APEX Accelerator link; calendar (.ics) export of deadlines; feedback button; reading attachment PDFs for the requirements checklist.

## 6. How I'll merge this in the morning

I'll review the `overnight-build` branch and merge it into `main` myself. Make that safe:
- the live database must upgrade cleanly through `init_db()` (rule 6)
- `daily_run.py` must keep working with the same command
- in `MORNING_REPORT.md`, list anything I must do after merging (new settings for `.env`, new packages to install with `python -m pip install -r requirements.txt`)

## 7. When you finish, or at 6:30 AM: write `MORNING_REPORT.md`

In simple language for a beginner:
1. What got built, step by step, and what didn't.
2. How to run it, and what to click to see each new feature.
3. A plain-English "how it works" for each feature, so I can explain it to an interviewer.
4. Decisions you made on your own, and why.
5. Anything broken, skipped or needing my input (keys, limits, choices).
6. SAM.gov calls used, USAspending calls used, and Claude API spend.
7. How to merge the branch, and what to do right after.
8. Suggested next 3 steps.

Commit it, and make sure `python -m pytest -q` passes on the final commit.

Start now with section 1, then Step 1. Go.
