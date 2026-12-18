# Putting Contract Finder online (notes, nothing deployed yet)

Today the site runs on your own Windows computer: Streamlit serves the pages, the data lives in
`contract_finder.db` (one SQLite file), and Windows Task Scheduler runs `daily_run.py` at 7:00 AM.
Moving it online means solving three things: **where the site runs**, **where the data lives**, and
**what runs the daily job**.

## The catch with Streamlit Community Cloud

[Streamlit Community Cloud](https://streamlit.io/cloud) is the easiest free host (connect the GitHub
repo, add the keys as "secrets"), but:

- **The SQLite file is wiped** whenever the app restarts or goes to sleep (after a few days without
  visitors, or on every new commit). Your profile, pipeline, notes and AI results would disappear.
- **It can't run a scheduled job.** There's no 7:00 AM task; code only runs when someone opens the page.
- The app is public unless you limit viewers (fine for a demo, not for a real company's pipeline).

So Community Cloud works for a **demo** with sample data, not for daily use.

## Options for the data

| Option | What changes | Cost | Notes |
|---|---|---|---|
| **Hosted Postgres** (Neon, Supabase, Railway) | Swap `sqlite3` for `psycopg` in `db.py`; small SQL tweaks (`datetime('now')`, `INSERT OR REPLACE`, `ON CONFLICT` mostly carry over) | Free tier, then ~$0-20/month | The usual choice; data survives restarts and can be shared by the site and the job |
| **Turso / libSQL** (hosted SQLite) | Keep SQLite SQL; change the connection in `db.py` | Free tier | Fewest code changes |
| **A small server with a disk** (Fly.io volume, Railway volume, a $5 VPS) | Nothing: keep the SQLite file on a persistent disk | ~$5/month | Simplest if one machine runs both the site and the job |
| **Keep it on your computer** and share it with Cloudflare Tunnel / Tailscale | Nothing | Free | Your computer must stay on |

## Options for the daily job

| Option | How | Notes |
|---|---|---|
| **GitHub Actions** (cron) | A workflow runs `python daily_run.py --console` every morning, with the keys as repository secrets | Free for small jobs; needs the shared database (Postgres/Turso), since the runner's disk is thrown away |
| **The host's scheduler** (Railway cron, Render cron job, Fly Machines schedule) | Same command on a schedule | Runs next to the site and can share its disk or database |
| **A VPS with cron** | `0 7 * * * cd /app && python daily_run.py` | Same machine as the site and the SQLite file |
| **Keep Windows Task Scheduler** | Unchanged | Only works while the site's data is on this computer |

## A sensible path

1. **Demo:** Community Cloud with a copy of the database made from test data, AI and email turned off.
2. **Real use, cheapest:** one small server (Railway or Fly.io with a volume) running both the Streamlit site
   and the daily job on a schedule, keeping SQLite on the volume. No code changes.
3. **Growing (several users):** Postgres + GitHub Actions or the host's cron, add sign-in (Streamlit's
   built-in OIDC login) and per-user digests; or move the front end to Next.js and keep Python for the job.

## Checklist before going online

- Put keys in the host's secret settings, never in the repo (`.env` stays local and is gitignored).
- Set `APP_URL` so digest links point at the real site.
- Add an email service key (`RESEND_API_KEY` or `SENDGRID_API_KEY`) plus `DIGEST_TO` and `DIGEST_FROM`, and
  verify the sender domain with that service.
- Keep `SAM_DAILY_CALL_LIMIT` at or below your SAM.gov key's real limit; only one place should run the daily job.
- Add sign-in before putting a real company's pipeline online.
- Back up the database (Postgres providers do this; for SQLite, copy the file daily).
