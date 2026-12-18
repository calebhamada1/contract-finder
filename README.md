# Contract Finder

Pulls new federal contract postings from SAM.gov every day, scores each one against your
company profile, and writes AI summaries of the best matches. See PLAN.md for the design.

## Setup (once)
1. `python -m pip install -r requirements.txt`
2. Copy `.env.example` to `.env` and fill in `SAM_API_KEY` and `ANTHROPIC_API_KEY`.

## Everyday use
- **Website:** `python -m streamlit run app.py --server.port 8765`, then open http://localhost:8765
- **Daily job (automatic):** Windows Task Scheduler runs `daily_run.py` at 7:00 AM as
  "Contract Finder daily pull". It catches up if the computer was off. Check `logs/daily.log`.
- **Daily job by hand:** `python daily_run.py --console`

## Other commands
| Command | What it does |
|---|---|
| `python sam_pull.py --days 3` | Pull postings from the last 3 days (about 3 SAM.gov API calls per 2,000 postings) |
| `python scoring.py` | Re-score every posting against the profile |
| `python ai.py --top 5` | AI-summarize the 5 best unsummarized matches (a few cents each) |

## Turning off the daily job
In PowerShell: `Unregister-ScheduledTask -TaskName "Contract Finder daily pull"`
(or open Task Scheduler and delete it).

## Files
- `app.py` and `views/`: the website pages
- `db.py`: database tables (`contract_finder.db`)
- `sam_pull.py`: SAM.gov API; `scoring.py`: fit scores; `ai.py`: Claude summaries
- `company.py`: profile; `pipeline.py`: pipeline tracking; `ui.py`: shared display code
- `daily_run.py` / `run_daily.bat`: the daily job
