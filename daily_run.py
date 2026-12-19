"""The daily job: pull, score, fetch descriptions for the top matches, AI briefs, past awards, digest.

Run by hand with:  python daily_run.py
Windows Task Scheduler runs it every day through run_daily.bat.
Everything it prints goes to logs/daily.log, so you can check what happened.
"""

import argparse
import contextlib
import os
import sys
import traceback
from datetime import date, datetime
from pathlib import Path

from db import get_conn, init_db

LOG_DIR = Path(__file__).parent / "logs"
MAX_CATCH_UP_DAYS = 30


def days_to_pull() -> int:
    """Cover every day since the last successful pull (if the computer was off), at least 1."""
    init_db()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT posted_to FROM pull_log WHERE fetched IS NOT NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if not row or not row[0]:
        return 1
    gap = (date.today() - date.fromisoformat(row[0])).days + 1  # +1 overlaps a day; repeats are skipped
    return max(1, min(gap, MAX_CATCH_UP_DAYS))


DEFAULT_DESCRIPTIONS = 5   # DESCRIPTIONS_PER_RUN: full texts fetched for the day's top matches
DEFAULT_AWARDS = 5         # USASPENDING_PER_RUN: award-history lookups for the day's top matches
BACKFILL_DAYS = 90


def _setting(name: str, default: int) -> int:
    from config import load_env
    load_env()
    try:
        return max(0, int(os.environ.get(name, default)))
    except ValueError:
        return default


def step(title: str):
    """Run one step of the job; a failure is printed and logged, and the next step still runs."""
    def wrap(fn):
        def inner(*a, **kw):
            print(f"\n{title}")
            try:
                return fn(*a, **kw)
            except Exception as e:  # noqa: BLE001 - one broken step must not stop the others
                print(f"  FAILED: {e}")
                traceback.print_exc(file=sys.stdout)
                return False
        return inner
    return wrap


@step("Step 1: pull new postings from SAM.gov")
def pull_step(backfill: bool) -> bool:
    from sam_pull import SamError, calls_today, daily_call_limit, pull
    days = BACKFILL_DAYS if backfill else days_to_pull()
    # A backfill may use what's left of today's SAM.gov calls, keeping some for descriptions.
    pages = max(1, daily_call_limit() - calls_today() - _setting("DESCRIPTIONS_PER_RUN", DEFAULT_DESCRIPTIONS)) \
        if backfill else 5
    print(f"  last {days} day(s){' (90-day backfill)' if backfill else ''}, up to {pages} page(s)")
    try:
        stats = pull(days=days, max_pages=pages)
    except SamError as e:
        print(f"  FAILED: {e}")
        return False
    print(f"  {stats['new']} new, {stats['updated']} updated ({stats['api_calls']} SAM.gov call(s))")
    return not stats["errors"]


@step("Step 2: score postings against your profile")
def score_step() -> bool:
    from scoring import score_all
    print(f"  scored {score_all()} posting(s)")
    return True


def top_matches(limit: int) -> list:
    from ai_briefs import top_postings
    from company import load_profile
    profile = load_profile()
    return top_postings(profile["id"], limit) if profile else []


@step("Step 3: fetch full descriptions for the top matches")
def descriptions_step() -> bool:
    from sam_pull import SamError, fetch_description
    from scoring import score_all
    limit = _setting("DESCRIPTIONS_PER_RUN", DEFAULT_DESCRIPTIONS)
    todo = [r for r in top_matches(50) if not r["description"]][:limit]
    if not todo:
        print("  nothing to fetch")
        return True
    done = 0
    for r in todo:
        try:
            fetch_description(r["notice_id"])
            done += 1
        except SamError as e:
            print(f"  stopped after {done}: {e}")
            break
    print(f"  fetched {done} of {len(todo)} description(s)")
    if done:
        score_all()  # new text can change scores (keywords, sole-source wording)
    return done == len(todo)


@step("Step 4: read attachments (PDF, Word) for the top matches")
def attachments_step() -> bool:
    # Attachment downloads don't use the SAM.gov API key, so they don't count toward its daily limit.
    import attachments
    # Your tracked postings first (the compliance matrix needs their files), then the top matches.
    rows = tracked_postings()
    ids = {r["notice_id"] for r in rows}
    rows += [r for r in top_matches(30) if r["notice_id"] not in ids]
    out = attachments.prefetch(rows)
    print(f"  {out['postings']} posting(s): {out['read']} file(s) read, {out['scanned']} scanned (no text), "
          f"{out['other']} skipped, {out['failed']} failed")
    return True


@step("Step 5: AI briefs (bid / no-bid) for the top matches, compliance matrices for your pipeline")
def ai_step(summaries: int, min_score: int) -> bool:
    import ai_briefs
    stats = ai_briefs.run()
    print(f"  {stats.line()}")
    ok = not stats.errors
    if not stats.errors:   # a key or credit problem would fail here too
        import compliance
        from company import load_profile
        profile = load_profile()
        if profile:
            out = compliance.run_for_pipeline(profile["id"])
            print(f"  compliance matrices: {out['built']} built, {out['current']} already up to date")
            for e in out["errors"][:3]:
                print(f"  compliance: {e}")
    if summaries:  # optional detailed Opus summaries, only for postings whose text is already saved
        from ai import SummaryError, summarize, top_unsummarized
        rows = [r for r in top_unsummarized(summaries * 3, min_score) if _has_description(r["notice_id"])][:summaries]
        for row in rows:
            try:
                summarize(row["notice_id"])
                print(f"  detailed summary: {row['title'][:60]}")
            except SummaryError as e:
                print(f"  detailed summary skipped: {e}")
                ok = False
    return ok


def tracked_postings() -> list:
    """Open postings in your pipeline as Interested, Pending or Bidding, soonest deadline first."""
    from company import load_profile
    from pipeline import ACTIVE
    from queries import OPEN_SQL
    profile = load_profile()
    if not profile:
        return []
    marks = ",".join("?" * len(ACTIVE))
    with get_conn() as conn:
        return conn.execute(
            f"""SELECT o.* FROM pipeline p JOIN opportunities o ON o.notice_id = p.opportunity_id
                WHERE p.company_id = ? AND p.status IN ({marks}) AND {OPEN_SQL}
                ORDER BY o.deadline_utc""", (profile["id"], *ACTIVE)).fetchall()


def _has_description(notice_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT description FROM opportunities WHERE notice_id=?", (notice_id,)).fetchone()
    return bool(row and row[0])


@step("Step 6: past awards and contracts ending soon (USAspending)")
def awards_step() -> bool:
    import awards
    out = awards.prefetch(top_matches(30), _setting("USASPENDING_PER_RUN", DEFAULT_AWARDS))
    print(f"  {out['looked_up']} looked up, {out['already_saved']} already saved")
    for e in out["errors"]:
        print(f"  {e}")
    # Incumbent and competitors for postings you're tracking (1-2 lookups each, saved a week).
    import competitors
    done = 0
    for opp in tracked_postings():
        if done >= _setting("COMPETITION_PER_RUN", 5) or out["errors"]:
            break
        if competitors.similar_query(opp) and not competitors.cached_for_posting(opp):
            try:
                competitors.for_posting(opp)
                done += 1
            except awards.AwardsError as e:
                print(f"  competition: {e}")
                break
    print(f"  competition for tracked postings: {done} looked up")
    # Contracts ending soon in your codes: refreshed once a week (3 lookups).
    import alerts
    from company import load_profile
    profile = load_profile()
    ok = not out["errors"]
    if profile and profile.get("naics_codes") and not alerts.is_fresh(alerts.cached_recompetes(profile)):
        try:
            r = alerts.recompetes(profile)
            print(f"  contracts ending soon: {len(r['items'])} (refreshed)")
        except awards.AwardsError as e:
            print(f"  contracts ending soon: {e}")
            ok = False
    return ok


@step("Step 7: email digest")
def digest_step() -> bool:
    import digest
    if not digest.due():
        print("  not due (or turned off)")
        return True
    out = digest.run()
    print(f"  {out['status']} Saved to {out.get('path', '-')}")
    return not out["status"].startswith("Not sent: the email")


def run(summaries: int = 0, min_score: int = 50, backfill: bool = False) -> bool:
    """The whole job. Each step has its own error handling, so one failure doesn't stop the rest."""
    results = [
        pull_step(backfill),
        score_step(),
        descriptions_step(),
        attachments_step(),
        ai_step(summaries, min_score),
        awards_step(),
        digest_step(),
    ]
    return all(r is not False for r in results)


def main() -> None:
    ap = argparse.ArgumentParser(description="Run the daily Contract Finder job.")
    ap.add_argument("--summaries", type=int, default=0,
                    help="also write detailed (Opus) summaries for this many top matches whose text is saved "
                         "(default 0; quick Haiku briefs always run)")
    ap.add_argument("--backfill", action="store_true",
                    help=f"pull the last {BACKFILL_DAYS} days instead of just the new ones (uses more SAM.gov calls, "
                         "still within the daily limit)")
    ap.add_argument("--min-score", type=int, default=50, help="only summarize matches scoring this or more")
    ap.add_argument("--console", action="store_true", help="print to the screen instead of the log file")
    args = ap.parse_args()

    LOG_DIR.mkdir(exist_ok=True)
    log_path = LOG_DIR / "daily.log"
    out = sys.stdout if args.console else open(log_path, "a", encoding="utf-8")
    try:
        with contextlib.redirect_stdout(out):
            print(f"\n===== Daily run {datetime.now():%Y-%m-%d %H:%M} =====")
            try:
                ok = run(args.summaries, args.min_score, args.backfill)
            except Exception:
                traceback.print_exc(file=out)
                ok = False
            print("Finished OK." if ok else "Finished with problems (see above).")
    finally:
        if out is not sys.stdout:
            out.close()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
