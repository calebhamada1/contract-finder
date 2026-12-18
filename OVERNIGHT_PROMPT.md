# Overnight build prompt: Contract Finder

You are working autonomously overnight on my Government Contract Finder. I'm asleep and can't answer questions. Make sensible decisions yourself, write them down, and keep going. Don't stop to ask. Work through as much of this as you can, in order.

## What this is
A free website that pulls new federal contract postings from SAM.gov every day, scores how well each one fits a company's profile, and tells small suppliers (especially small defense manufacturers like machine shops and marine parts suppliers) which bids are worth their time. It works for any company: users enter their own capabilities. The goal isn't money. It's a polished, live, reputable-feeling product I can put on GitHub, get real users on, and show defense-tech recruiters (Saronic, Anduril).

Stack: Python + Streamlit + SQLite (already started in this folder; see PLAN.md, db.py, sam_pull.py). Stay on Streamlit for now, but keep the data, scoring and AI logic in plain Python modules separate from the UI, so the front end can later move to Next.js without rewriting the back end.

Data model (already agreed): Companies, Opportunities, Matches (score + reasons), Pipeline (statuses: Interested, Pending, Bidding, Won, Lost, Archived, Deleted). v1 has no logins and one shared company profile, but design the DB so users belong to a company (company accounts come later).

Screens (already agreed): Profile, Today's Matches, All New Postings, Search, Posting detail, Pipeline dashboard.

## Ground rules (important)
1. **Git:** Make a new branch `overnight-build`. Commit after every working feature with a clear message. Never commit `.env`, API keys, or the database file. Check `.gitignore` first. Don't push to main, and don't force-push.
2. **API keys:** Read keys from `.env` only (`SAM_API_KEY`, `ANTHROPIC_API_KEY`). Never print them or write them anywhere else.
3. **SAM.gov rate limit:** My personal key may be capped at about 10 calls per day. Do NOT burn calls testing. Make at most 2 to 3 real calls total tonight, save the raw responses to `tests/fixtures/`, and build and test everything else against those saved files. Cache everything. Handle HTTP 429 with backoff.
4. **Claude API cost:** Use the cheapest Haiku model for summaries and extraction. Cache every AI result in the DB so nothing is paid for twice. Add a hard cap setting (default $2 per run) and stop AI calls once it's reached. Run AI on at most about 50 postings tonight.
5. **No real company data:** Use made-up test companies only. Never use any Saronic or employer data.
6. **Tests:** Add pytest tests for scoring, eligibility blocks, data parsing/dedup and the digest. Run them before each commit. Don't commit failing code. If something can't be finished, leave it behind a clear TODO and move on.
7. **Don't install anything system-wide.** Use `requirements.txt`, and keep dependencies few and well known.
8. **Explain for a beginner:** I'm new to coding and must be able to explain this to an interviewer. Keep code simple and readable, with short comments on the *why*.

## Build order (do in this order; finish each before the next)

### Phase 1: Solid data (Now)
- SAM.gov Get Opportunities pull: all notice types, labeled in plain words (Sources Sought, Presolicitation, Solicitation, Combined Synopsis, Award, Special Notice).
- Store the full description text (it's a separate link fetched with the key) and attachment links (`resourceLinks`).
- Dedupe by notice ID, update on amendments, and keep an amendment history ("Updated 2 days ago: deadline moved").
- Mark postings closed after the deadline and hide them by default.
- Log every pull (time, new, updated, errors) in a `pull_log` table.
- Turn codes into words: NAICS → name (e.g. 332710 → Machine Shops), set-aside codes → names, PSC → description. Bundle small lookup CSVs in `data/`.
- Clean messy fields: agency names, title case, states, dollar amounts found in the text.

### Phase 2: Profile + explainable fit score (Now)
- Profile: primary and other NAICS, PSC codes, capability keywords, set-asides they qualify for (Small Business, 8(a), HUBZone, WOSB, SDVOSB), states, contract size they can handle. Then (Next): machines and processes (CNC, welding, composites), certs (ISO 9001, AS9100, ITAR registration, CMMC level), clearance yes/no, and "never show me" words and agencies.
- Score 0 to 100 from visible parts: NAICS match, PSC match, keyword hits, set-aside eligibility, location, time left before the deadline. Show plain-English reasons next to the score AND what lowered it ("8(a) only, and you're not 8(a)").
- **Hard eligibility blocks:** "Not eligible" badge, not just a low score.
- **Niche defense-manufacturer boost:** extra weight for product PSCs (groups 10 to 99), DoD buyers, NSN parts, drawings attached, small quantities. Add a note that some parts buys also appear on DLA DIBBS.
- "Not for me" and "Interested" clicks nudge future scores (simple keyword/agency weights).
- Score and summarize during the pull job, never on page load.

### Phase 3: Screens that feel professional (Now/Next)
- Lists: filters (NAICS, PSC, set-aside, agency, state, notice type, posted date, deadline, score); sort by best fit, newest, deadline soonest; rows show title, agency, score, set-aside badge, deadline countdown (red under 7 days), and notice type. Use pagination or "load more", plus helpful empty states.
- Keyword search across title, description (and attachments text if available), with highlighted matches. Saved searches with names.
- Posting detail: AI summary at the top, key facts (value if stated, quantity, location, product/service type, deadline, question deadline, set-aside, agency, contracting officer name and email), score with reasons, full description, attachments, a big "Open on SAM.gov" button, amendment history, one-click Add to pipeline, notes, and "Not for me".
- Pipeline board with the stages above, one-click moves, due dates, owner, notes, and a "closing this week" section.
- Design: one accent color, one clean font, consistent spacing, a name and a simple logo, a custom Streamlit theme (`.streamlit/config.toml`), consistent badge colors (green eligible, amber closing soon, gray closed), mobile-friendly layout, loading spinners, and friendly errors (no stack traces).
- Trust: "Data from SAM.gov, last updated <time>" on every page, links back to the official source, a clear "not a government site" note, and a "How the score works" page and an About page.
- Speed: pages read only from the DB; add indexes on deadline, NAICS and score; aim for under 2 seconds.

### Phase 4: AI features (Claude API, Haiku)
- A 3 to 5 line plain-English summary per posting (what, how many, where, by when).
- Extract key facts into fields (quantity, delivery date, place, estimated value, contact).
- **AI bid/no-bid:** recommendation + confidence + reasons, using a standard checklist (fit, requirements, competition, cost, risk, time).
- **Requirements checklist** pulled from the RFP: required certs, forms, past performance, page limits, submission method, every deadline. The user can tick items off.
- Label all AI output as AI, link to the source text, cache results, and respect the spend cap.

### Phase 5: Past awards (USAspending, free, no key)
- For each posting, pull past awards by NAICS/PSC/agency: past winners, amounts, dates. Show an "Award history" box on the detail page and a competition signal (how many winners, and whether one incumbent dominates). Cache results; save fixtures for tests.

### Phase 6: Daily email digest
- Build the digest: top 5 to 10 new matches (score, one-line summary, deadline, link) plus pipeline items closing this week. Render it to an HTML file in `outbox/` with a preview page in the app. Write the sending code for Resend or SendGrid, but leave it OFF unless a key is in `.env`. Include daily/weekly choice and an unsubscribe link placeholder.

### Phase 7: Launch prep
- One scheduler-ready script (`run_daily.py`) that does pull → score → summarize → digest.
- A 90-day backfill option (respecting the rate limit; off by default).
- A strong README: one-sentence pitch, the problem, screenshots placeholder, how it works (Mermaid architecture diagram), how scoring works, how to run it, data sources, roadmap.
- CSV export of matches and pipeline. Basic usage counter (page views, saved searches) stored locally.
- Notes on deploying to Streamlit Community Cloud (don't deploy).

## Later (only if everything above is done)
SAM.gov Entity API UEI auto-fill for the profile; agency forecasts; "ask this posting a question" chat; capability statement / sources sought draft; accuracy test of the score on a hand-labeled set; instant alert for scores over 90; APEX Accelerator link; calendar (.ics) export of deadlines; feedback button.

## When you finish (or run out of time), write `MORNING_REPORT.md`
In simple language for a beginner:
1. What got built, phase by phase, and what didn't.
2. How to run it and what to click to see each new feature.
3. A plain-English "how it works" for each feature, so I can explain it to an interviewer.
4. Decisions you made on your own, and why.
5. Anything broken, skipped or needing my input (keys, limits, choices).
6. How many SAM.gov calls and roughly how much Claude API spend you used.
7. Suggested next 3 steps.

Start now with Phase 1. Go.
