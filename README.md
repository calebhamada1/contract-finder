# Contract Finder

**Find the federal contracts worth your time, without reading every SAM.gov posting.**

Every day the U.S. government posts thousands of contract opportunities on SAM.gov. A small
company can't read them all, and the site's search doesn't know what *your* company does or
which postings you can actually win. Contract Finder pulls the new postings every morning,
scores each one against your company profile, explains the score in plain words, writes a
quick AI bid / no-bid note for the best ones, shows who won similar work before, and emails
you a short digest.

![Today's Matches: postings scored 0-100 with the reasons behind each score](docs/1-todays-matches.png)

| AI bid / no-bid analysis | Market map |
|---|---|
| ![A posting page with Claude's bid / no-bid analysis](docs/2-ai-bid-analysis.png) | ![Map of 2,288 federal postings by state](docs/3-market-map.png) |

![Contracts ending soon, from USAspending data](docs/4-contracts-ending-soon.png)

## About this project

I built Contract Finder to learn how to build real software with an AI coding agent
([Claude Code](https://claude.com/claude-code)). I planned the features and broke them into steps, and the
agent wrote the code. Then I reviewed it, tested it in the browser and fixed what broke. It runs on live
government data (thousands of real SAM.gov postings) for a made-up test company, "Sample IT Co."

- **Stack:** Python, Streamlit, SQLite, Plotly, the Claude API, and the SAM.gov and USAspending REST APIs
- **Size:** about 9,300 lines of Python and 227 automated tests. The tests use fake versions of every outside
  service, so they never call a real API.
- **Guardrails:** a daily limit on SAM.gov calls, a spending cap on AI, and cached AI results so nothing is
  paid for twice. Every AI answer is labeled as AI-written.

## What you can do

- **Today's Matches:** a dashboard with your top 5, what's new since your last visit, what closes this week.
- **All Postings / Search:** filters (industry, product code, set-aside, agency, state, type, dates), chips you
  can remove, saved searches that work like alerts, CSV export.
- **Posting page:** fit score with reasons, deadline countdown, key facts, an **AI bid / no-bid** with reasons
  from a fixed checklist, a **requirements checklist** you can tick off, and amendment history.
- **Compliance matrix:** Claude reads the solicitation and its attachments and lists every item a proposal
  must meet: instructions (volumes, page limits, format), how offers are judged, every "shall" in the work,
  required forms and every deadline. Each item keeps its exact source text, checked against the document.
  Track each item (Not started / Drafting / Done / N/A) with an owner and notes, see a proposal outline by
  volume, and export to Excel. On a real 5-attachment posting: 20 items, 19 quotes verified, $0.003.
- **Competition:** on each posting, the **likely incumbent** (a contract number named in the posting is looked
  up exactly; otherwise past contracts are matched on title words, office, end date and state), quotes from
  the posting that mention the incumbent, who wins similar work, and what contracts like it are worth. Below
  that, agency-wide award history for the industry code.
- **Competitors:** the companies with the most contract dollars in your NAICS codes (small businesses or all),
  and a profile for any company: total won, where they win, typical contract size, and their contracts
  ending in the next 12 months (openings to compete or to team).
- **Ask a posting anything:** type a question ("Do I need a clearance?") and Claude answers from the
  posting and its attachments, with exact quotes. The app checks every quote really appears in the file it
  names, and flags any it can't find.
- **Alerts:** when a posting in your pipeline is amended (deadline moved, new version), it shows on the
  dashboard and in the digest until you mark it seen.
- **Contracts Ending Soon:** past contracts in your industry codes that end in the next 12 months, with the
  current holder and value, from USAspending. The agency usually buys again, so it's a months-early heads-up.
  Pick a current holder to open their company profile.
- **Agency Forecasts:** upload a forecast spreadsheet (GSA's forecast tool or any agency's, CSV or Excel).
  Columns are detected for you; each planned buy is scored against your profile, and flagged when it shows
  up on SAM.gov as a real posting.
- **Win/loss tracking:** record what happened on each bid (your price, who won, why). The Pipeline page shows
  your win rate, results by agency and why you lose; wins count 3x in the score's learning.
- **Pipeline:** track what you're pursuing (Interested -> Pending -> Bidding -> Won/Lost) with owner, due date
  and notes.
- **Email Digest:** daily or weekly email of your best new matches and pipeline deadlines (saved to `outbox/`
  until you set up an email service).

## How it works

```mermaid
flowchart LR
    subgraph Daily job ["daily_run.py (7:00 AM, Windows Task Scheduler)"]
        P[1. Pull new postings] --> S[2. Score]
        S --> D[3. Fetch full text<br/>for top matches]
        D --> T[4. Read attachments<br/>PDF / Word]
        T --> A[5. AI briefs + compliance<br/>Claude Haiku]
        A --> W[6. Past awards +<br/>competition]
        W --> G[7. Digest]
    end
    SAM[(SAM.gov API)] --> P
    SAM --> D
    CL[(Claude API)] --> A
    USA[(USAspending API)] --> W
    P & S & D & T & A & W --> DB[(SQLite<br/>contract_finder.db)]
    G --> OUT[outbox/ HTML<br/>or email]
    DB --> UI[Streamlit website<br/>app.py + views/]
    UI -- buttons --> CL
    UI -- buttons --> USA
```

1. **Pull** (`sam_pull.py`): asks SAM.gov for postings from the last day (or catches up if the computer was
   off). Every SAM.gov call is counted, and the job stops before the daily limit (`SAM_DAILY_CALL_LIMIT`, 8).
   Amendments are linked to the original posting so you see what changed (`history.py`).
2. **Score** (`scoring.py`): compares each posting with your profile and gives 0-100 with reasons.
3. **Descriptions:** fetches the full text for the day's top matches only (`DESCRIPTIONS_PER_RUN`, 5).
4. **Attachments** (`attachments.py`): downloads the attached files of postings in your pipeline, then the top
   matches (`ATTACHMENTS_PER_RUN`, 5 postings),
   and pulls the text out of PDFs and Word files. That's where most real requirements live. These downloads
   don't use the SAM.gov API key. Scanned PDFs are marked; each file is read once.
5. **AI briefs** (`ai_briefs.py`): Claude Haiku reads the saved posting and its attachments, and writes a short
   summary, key facts, and a bid / no-bid with reasons; plus a requirements checklist. On a real posting,
   reading the attachments took the checklist from 6 items to 14 (forms, emails, signatures). Results are
   cached in the database, and a spend cap (`AI_SPEND_CAP_USD`, $2.00 per run) stops it before it can go over.
   50 briefs cost about $0.03. Postings in your pipeline also get a compliance matrix (`compliance.py`,
   `COMPLIANCE_PER_RUN`, 3), rebuilt when new attachments are read.
6. **Past awards** (`awards.py`): looks up contracts from the last 3 years with the same industry code at the
   same agency on USAspending.gov, and turns them into a competition signal. Postings in your pipeline also
   get the likely incumbent and who wins similar work (`competitors.py`, `COMPETITION_PER_RUN`, 5).
7. **Digest** (`digest.py`): builds the email and saves it to `outbox/`; sends it only if an email key is set.

Each step has its own error handling, so if SAM.gov is down the AI and digest steps still run on what's saved.

## How the score works

Six parts add up to 100:

| Part | Points | What earns them |
|---|---|---|
| Industry code (NAICS) | 30 | Same 6-digit code as one of yours; partial credit for the same family |
| Product/service code (PSC) | 15 | Matches the product/service codes in your profile |
| Keywords and processes | 25 | Your capability words and processes (e.g. "CNC machining") in the title and text |
| Set-aside | 15 | Set aside for a certification you hold (open competition gets 8) |
| Location | 10 | In a state you work in |
| Time left | 5 | Enough days to respond |

Then adjustments: a boost of up to +10 for manufacturers on parts buys, minus points for requirements you
don't meet (security clearance, quality certifications, size), and up to +/-10 learned from your
"Interested" / "Not for me" clicks. Caps keep bad fits low (deadline passed 0, not eligible 15, no code or
keyword fit 20, sole-source 25). The site's **How the score works** page explains it with examples.

## Run it

You need Python 3.10 or newer and a free SAM.gov API key.

```powershell
python -m pip install -r requirements.txt
copy .env.example .env        # then paste your keys into .env
python -m streamlit run app.py --server.port 8765
```

Open http://localhost:8765. The first time, the guided setup asks about your company (about two minutes).

| Command | What it does |
|---|---|
| `python daily_run.py --console` | Run the whole daily job now and print what happens |
| `python daily_run.py --backfill` | Same, but pull the last 90 days (uses more SAM.gov calls, still within the limit) |
| `python sam_pull.py --days 3` | Only pull postings from the last 3 days |
| `python scoring.py` | Re-score every posting against the profile |
| `python ai_briefs.py --top 50` | AI briefs for the top 50 matches (about $0.03 with Haiku) |
| `python ai.py --top 5` | Detailed AI summaries (Opus) for the top 5 (a few cents each) |
| `python -m pytest -q` | Run the tests (no real API calls) |

The daily job runs at 7:00 AM through Windows Task Scheduler ("Contract Finder daily pull" ->
`run_daily.bat`) and writes to `logs/daily.log`. To turn it off:
`Unregister-ScheduledTask -TaskName "Contract Finder daily pull"`.

### Settings (`.env`)

| Setting | Default | What it does |
|---|---|---|
| `SAM_API_KEY` | (required) | Your SAM.gov public API key |
| `ANTHROPIC_API_KEY` | | Claude API key (or run `ant auth login` on this computer) |
| `SAM_DAILY_CALL_LIMIT` | 8 | Most SAM.gov calls per day (pull pages + description fetches) |
| `DESCRIPTIONS_PER_RUN` | 5 | Full texts the daily job fetches for the top matches |
| `ATTACHMENTS_PER_RUN` | 5 | Top matches whose attachments the daily job reads |
| `ATTACHMENT_FILES_PER_DAY` | 150 | Most attachment files downloaded per day |
| `AI_MODEL` | `claude-haiku-5-5` | Model for AI briefs |
| `AI_SPEND_CAP_USD` | 2.00 | Most one run of AI briefs may spend |
| `AI_BRIEFS_PER_RUN` | 25 | Postings the daily job briefs |
| `COMPLIANCE_PER_RUN` | 3 | Compliance matrices the daily job builds (pipeline postings only) |
| `COMPETITION_PER_RUN` | 5 | Incumbent / competition lookups for pipeline postings per run |
| `USASPENDING_PER_RUN` | 5 | Award-history lookups the daily job makes |
| `USASPENDING_DAILY_CALL_LIMIT` | 40 | Most USAspending calls per day |
| `AWARDS_CACHE_DAYS` | 14 | How long a past-awards lookup is reused |
| `RESEND_API_KEY` / `SENDGRID_API_KEY` | | Email service for the digest (off when empty) |
| `DIGEST_TO` / `DIGEST_FROM` | | Who gets the digest, and the sender address |
| `APP_URL` | `http://localhost:8765` | Your site's address, for links in the digest |

## Data sources

- **Contract postings:** [SAM.gov Get Opportunities API](https://open.gsa.gov/api/get-opportunities-public-api/)
  (free key, about 10 calls a day on a basic key).
- **Past awards, incumbents, competitors and code names:** [USAspending.gov API](https://api.usaspending.gov)
  (free, no key).
- **AI briefs and summaries:** [Claude](https://www.anthropic.com/claude) by Anthropic. Always labeled as
  AI-written, with a link to the posting.

## Files

| File | What's in it |
|---|---|
| `app.py`, `views/` | The website: one file per page |
| `ui.py`, `list_ui.py` | Shared look and building blocks (cards, badges, filter rail) |
| `db.py` | Database tables; `init_db()` upgrades an older database safely |
| `sam_pull.py`, `history.py` | SAM.gov pulls, the call guard, amendment history |
| `scoring.py`, `feedback.py` | Fit scores and learning from your clicks |
| `attachments.py` | Downloads attachments and reads PDF / Word text |
| `forecasts.py` | Forecast spreadsheet import, column guessing, scoring, posted matches |
| `outcomes.py` | Win/loss results and your track record |
| `alerts.py` | Changes to tracked postings; contracts ending soon (recompetes) |
| `qa.py` | "Ask" tab: questions answered from the posting, with checked quotes |
| `compliance.py` | Compliance matrix: requirements from the solicitation, checked quotes, status, Excel export |
| `competitors.py`, `competitors_ui.py` | Likely incumbent, who wins similar work, top companies, company profiles |
| `ai_briefs.py`, `ai.py` | Claude: quick briefs (Haiku) and detailed summaries (Opus) |
| `awards.py`, `awards_ui.py` | Past awards from USAspending |
| `digest.py` | The email digest |
| `listing.py`, `queries.py`, `codes.py`, `clean.py` | Filters, shared SQL, code names, text clean-up |
| `company.py`, `pipeline.py`, `state.py`, `export.py` | Profile, pipeline, small settings, CSV / calendar / Excel export |
| `daily_run.py`, `run_daily.bat` | The daily job |
| `tests/` | Tests with saved fixtures; they never call a real API |

## Roadmap

- SAM.gov Entity API to fill in the profile from your UEI
- Automatic agency forecast feeds (today you upload the spreadsheet)
- Draft a capability statement / sources-sought response
- Accounts for teams, so the digest and pipeline are per person
- A custom front end (Next.js) for drag-and-drop pipeline and instant filtering
