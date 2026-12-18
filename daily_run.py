"""The daily job: pull new SAM.gov postings, re-score them, and summarize the best matches.

Run by hand with:  python daily_run.py
Windows Task Scheduler runs it every day through run_daily.bat.
Everything it prints goes to logs/daily.log, so you can check what happened.
"""

import argparse
import contextlib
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


def run(summaries: int, min_score: int) -> bool:
    from ai import SummaryError, summarize, top_unsummarized
    from sam_pull import SamError, pull

    ok = True
    days = days_to_pull()
    print(f"Step 1: pull postings from the last {days} day(s)")
    try:
        stats = pull(days=days)
        print(f"  {stats['new']} new postings ({stats['api_calls']} SAM.gov API calls)")
    except SamError as e:
        print(f"  FAILED: {e}")
        return False  # nothing new to summarize

    if summaries:
        todo = top_unsummarized(summaries, min_score)
        print(f"\nStep 2: AI summaries for the top {len(todo)} unsummarized match(es) scoring {min_score}+")
        for row in todo:
            print(f"  [{row['fit_score']}] {row['title'][:70]} ...", end=" ", flush=True)
            try:
                print(summarize(row["notice_id"])["verdict"])
            except SummaryError as e:
                print(f"skipped: {e}")
                ok = False
            except SamError as e:
                print(f"stopped: {e}")
                return False
    return ok


def main() -> None:
    ap = argparse.ArgumentParser(description="Run the daily Contract Finder job.")
    ap.add_argument("--summaries", type=int, default=5,
                    help="AI summaries to write for the best new matches (default 5, 0 for none)")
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
                ok = run(args.summaries, args.min_score)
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
