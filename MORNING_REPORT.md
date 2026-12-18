# Morning report: overnight build, 2026-12-18

Everything is on the `overnight-build` branch, one commit per step, nothing pushed or merged.
All 8 steps are done, plus five small "Later" items. **142 tests pass.** Real usage tonight: **0 SAM.gov calls**, **23 USAspending
calls**, **$0.03 of Claude API** (Haiku). Details of every decision are in `PROGRESS.md`.

---

## 1. What got built

| Step | What it added | Status |
|---|---|---|
| 1. Safety net | 42 tests: scoring, data, a test that upgrades an old database, and a "smoke test" that opens every page. Test data comes from your database (no API calls). | Done |
| 2. Solid data | Amendment history (what changed between versions of a posting), "show closed" toggle, a SAM.gov call guard, plain names for industry and product codes, award/justification notices pulled and labeled. | Done |
| 3. Profile + score | A 4-step guided profile setup; a score made of 6 parts with reasons; "Not eligible" badge; boost for manufacturers; learning from your "Interested" / "Not for me" clicks. | Done |
| 4. Professional screens | Dashboard home page, filter rail with removable chips, quick Save / Not for me buttons, New/Updated badges, two-column posting page, pipeline board with owner and due date, CSV export, "How the score works" and "About" pages. Checked at desktop and phone width. | Done |
| 5. AI features | Bid / no-bid with reasons, key facts and a short summary for each top posting (Claude Haiku); a requirements checklist you can tick off; results saved so you never pay twice; a spend cap. Real run: 50 postings for $0.0252. | Done |
| 6. Past awards | "Award history" tab: who won similar contracts in the last 3 years, how much, and a competition signal. Data from USAspending.gov. | Done |
| 7. Digest | Daily or weekly email of new matches and pipeline deadlines. Preview page; saved to `outbox/`. Sending code for Resend/SendGrid that stays off without a key. | Done |
| 8. Launch prep | The daily job now runs 6 steps, each protected from the others' failures; a 90-day backfill option; new README with a diagram; `CLAUDE.md`; `DEPLOY.md`. | Done |

**Also added from the "Later" list** (after the main steps were done):
- **Calendar export:** "Add to calendar" on each posting, and "Add deadlines to your calendar (.ics)" on the
  Pipeline page. The file has each deadline plus a reminder the day before.
- **Excellent-fit alert:** postings scoring 90+ get a green banner at the top of Today's Matches and are
  called out first in the digest subject line.
- **APEX Accelerator link** on every posting page (free government-funded bid help).
- **Send feedback** button in the footer of every page; notes are saved on this computer and listed on About.
- **Score accuracy test** (`tests/test_score_accuracy.py`): 23 postings hand-labeled good or bad fit for two
  made-up companies (a machine shop and an IT firm). The score agrees on all 23 today. Honest caveat: I wrote
  the labels myself from titles and codes, so it guards against the score getting *worse*, not proof it's
  right. Add your own labels to `tests/fixtures/fit_labels.json` to make it mean more.

**Not built:** reading attachment PDFs, UEI auto-fill, agency forecasts, posting Q&A chat, capability
statement drafts.

## 2. How to run it and what to click

```powershell
cd "C:\Users\caleb\Downloads\Contract Finder overnight"
python -m streamlit run app.py --server.port 8766
```

Then open http://localhost:8766 (this workspace has its own copy of your database, so it's safe to click around).

- **Today's Matches** (home): tiles at the top, your top 5, "Closing this week", pipeline counts. Cards with
  an AI brief show **AI: Bid / Maybe / No bid**.
- **Click any posting title** to open the posting page:
  - **Overview** tab: the **Bid / no-bid** box (AI-written, with reasons for fit, requirements, competition,
    cost, risk, time). Posting without one? Click **Get a bid / no-bid** (costs well under a cent).
  - **Checklist** tab: tick items off; ticks are saved. Try "Software Support Service" (it has 7 items).
  - **Award history** tab: click **Look up past awards** (free). The top matches are already looked up.
  - Right side: score, countdown, **Open on SAM.gov**, add to pipeline, key facts (AI-found facts end in "(AI)").
- **All Postings**: filters in the left sidebar, chips above the results (click the x to remove), Table toggle.
- **Search**: type words, **Save search** turns it into an alert.
- **Pipeline**: change a status from the card; set owner and due date on the posting page.
- **Email Digest**: on/off, Daily/Weekly, and a live preview of the email. A sample is in `outbox/`.
- **Company Profile**: the guided setup, or the tabs to edit.
- **About**: data sources, your usage, and AI spend.

## 3. How each feature works (plain English, for an interviewer)

- **Pulling postings.** Each morning the job asks SAM.gov's API for postings from the last day (more if the
  computer was off). Every call is written to an `api_calls` table first, and the code refuses to go past a
  daily limit, so we can't burn through the key's quota.
- **Amendments.** SAM.gov gives every amendment a new ID. We link versions by solicitation number + agency,
  compare them field by field, and store what changed, so the page can say "Deadline moved from Jan 5 to Jan 12".
- **The score.** Six parts add to 100: industry code 30, product/service code 15, keywords 25, set-aside 15,
  location 10, time left 5. Then adjustments (manufacturer boost, missing certifications, learned
  preferences) and caps (closed = 0, not eligible = 15, sole-source = 25). Every point has a reason, so the
  page can explain the number instead of just showing it.
- **Learning from clicks.** "Interested" and "Not for me" nudge scores of similar postings (same title words,
  same buying office) by a few points, capped at +/-10, so the list slowly fits you better.
- **AI bid / no-bid.** We send Claude Haiku the saved posting plus your profile and ask for a fixed JSON shape
  (structured output), so the answer always has the same fields. Each answer is saved with the model name
  and prompt version; if it's already saved we don't ask again. Before each call we estimate the worst-case
  cost and stop if it would pass the cap. If Claude declines or the answer is cut off, nothing is saved.
- **Requirements checklist.** Same idea, from the full description text: certifications, forms, page
  limits, how to submit, every deadline. Your ticks are stored separately, so a new checklist doesn't wipe them.
- **Award history.** USAspending.gov is the government's spending database. We ask for contracts from the
  last 3 years with the same industry code at the same agency, then count winners: one company with most of
  the money = "dominated"; under 8 winners = "a few repeat winners"; otherwise "spread across many winners".
  Results are cached for 14 days.
- **Digest.** Gathers new matches since the last digest and pipeline items due within 7 days, renders an
  email-friendly HTML page (tables and inline styles, because email apps ignore stylesheets), saves it to
  `outbox/`, and sends it only if an email service key is set.
- **Daily job.** Six steps (pull, score, fetch full text for the top 5, AI briefs, past awards, digest). Each
  step is wrapped in its own error handler, so if SAM.gov is down the rest still runs on saved data.
- **Tests.** Every test gets a fresh, empty database, and fake versions of SAM.gov, Claude and USAspending,
  so tests are free, fast and repeatable.

## 4. Decisions I made on my own (and why)

- **Haiku briefs live in a new file (`ai_briefs.py`)** next to your existing Opus "Summarize with Claude"
  button (`ai.py`), which still works and now shows as "Detailed summary". Why: keeps the cheap batch work
  and the expensive on-demand summary separate and easy to explain.
- **AI results are also keyed by company**, not just posting + kind + model + prompt version, because the
  bid / no-bid judges fit against a profile.
- **The daily job no longer writes Opus summaries by default** (`--summaries` default went from 5 to 0), and
  when you ask for them it only uses postings whose text is already saved. Why: the plan says batch AI must
  never trigger a SAM.gov description fetch, and Haiku briefs now cover the daily need for about 1/40th of
  the price. Add `--summaries 5` back if you want them.
- **Award notices are pulled but never scored or shown as matches**, they get a "can't bid" label.
- **"Not eligible" postings are hidden from your matches and "Not for me" postings from your lists**, never deleted: the "Show not eligible" toggle brings the first back, and "Show this again" on a posting page undoes the second.
- **Competition signal thresholds** (more than 50% of the money = dominated; under 8 winners = few) are my
  judgment from looking at real results; easy to change in `awards.py`.
- **Unsubscribe is a placeholder** that turns the digest off for this install; real per-person unsubscribe
  needs user accounts.
- **Very long descriptions are cut at 40,000 characters** for AI briefs, to keep each call cheap. None were
  that long tonight.
- **`APP_URL` defaults to http://localhost:8765** (your live port) for links in the digest.
- More small ones (amendment linking rules, score weights, feedback sizes) are listed in `PROGRESS.md`.

## 5. Broken, skipped, or needs your input

- **Not tested for real:** pulling from SAM.gov and fetching descriptions (I made 0 SAM.gov calls; both are
  covered by tests with fakes and use the same code as before), and actually sending email (no key, by design).
- **SAM.gov calls per day will go up.** Pulls now include award and justification notices (more pages), and
  the job fetches full text for the top 5 matches (1 call each, about a minute each). Expect roughly 3 pull
  calls + 5 description calls. The guard stops at `SAM_DAILY_CALL_LIMIT` (8). If your key's cap is about 10,
  that's fine; to be safe, set `DESCRIPTIONS_PER_RUN=2`.
- **Haiku sometimes writes filler lines** like "Quantity is not stated." A prompt tweak would fix it (it
  would re-brief each posting once, about $0.0005 each).
- **The digest email hasn't been checked in real email apps** (Gmail/Outlook), only in a browser.
- **Your input:** do you want the daily job to keep writing Opus summaries? Which email service, if any?

## 6. API usage tonight

| Service | Calls | Cost | What for |
|---|---|---|---|
| SAM.gov | **0** | free | Not needed; fixtures came from your database |
| USAspending.gov | **23** | free | 11 code-name downloads, 2 test calls, 10 award lookups for top matches |
| Claude API (Haiku 5.5) | **52** | **$0.0252** | 50 bid / no-bid briefs + 2 checklists |

## 7. How to merge, and what to do after

1. **Back up your live database first:** copy `C:\Users\caleb\Downloads\Contract Finder\contract_finder.db`
   somewhere safe.
2. In your main folder: `git merge overnight-build` (from `main`). Nothing was changed in that folder tonight.
3. `python -m pip install -r requirements.txt` (only `pytest` is new).
4. Run the tests: `python -m pytest -q`.
5. Open the site once (or run `python daily_run.py --console`): the database upgrades itself through
   `init_db()`, adding new tables and columns only. Nothing is deleted or renamed; this was tested on a copy
   of your database.
6. **Optional `.env` settings** (all have safe defaults; see `.env.example`): `SAM_DAILY_CALL_LIMIT`,
   `DESCRIPTIONS_PER_RUN`, `AI_MODEL`, `AI_SPEND_CAP_USD`, `AI_BRIEFS_PER_RUN`, `USASPENDING_PER_RUN`,
   `USASPENDING_DAILY_CALL_LIMIT`, `AWARDS_CACHE_DAYS`, `RESEND_API_KEY` / `SENDGRID_API_KEY`, `DIGEST_TO`,
   `DIGEST_FROM`, `APP_URL`.
7. The scheduled task keeps working unchanged (`run_daily.bat` -> `daily_run.py`, same command).

## 8. Next 3 steps

1. **Run one real daily job** after merging (`python daily_run.py --console`) and read `logs/daily.log`, to
   confirm the SAM.gov pull and description fetches with your key.
2. **Pick an email service** (Resend is simplest), verify a sender address, and add the key + `DIGEST_TO`.
3. **Read attachments**: most requirements live in the PDFs. Feed them to the checklist (it already has a
   place for them).

## Needs a custom front end (Next.js)

Streamlit reruns the whole page on every click, so some things it can't do well:

- True drag-and-drop on the pipeline board (today you change status from a menu).
- Sticky side panels that stay put while the list scrolls (filters, the posting rail).
- Instant filtering as you type, without the page reloading.
- Smooth "Load more" / infinite scroll and keeping your scroll position.
- Per-user sign-in, team sharing and real unsubscribe links.
- Fine control over mobile layouts (today's phone fixes are CSS workarounds).
