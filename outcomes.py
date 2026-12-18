"""Win/loss tracking: what happened to each bid, and what your track record says.

When a pipeline posting is marked Won, Lost or Archived (didn't bid), you can record the result: your
price, who won and at what price, and why. The Pipeline page turns that into a win rate, money won,
results by agency, and the most common reasons for losing. Wins also count extra in the click learning
(feedback.py), so similar postings score a little higher.
"""

from collections import Counter, defaultdict

from clean import department_name
from db import get_conn, init_db

OUTCOMES = ["Won", "Lost", "No bid"]
STATUS_TO_OUTCOME = {"Won": "Won", "Lost": "Lost", "Archived": "No bid"}
REASONS = {
    "Won": ["Best price", "Best technical approach", "Past performance", "Only offer", "Other / not told"],
    "Lost": ["Price", "Technical approach", "Past performance", "Missed a requirement", "Incumbent kept it",
             "Other / not told"],
    "No bid": ["Not a good fit", "Not enough time", "Couldn't meet a requirement", "Too big or too small",
               "Strong incumbent", "Other"],
}


def save(company_id: int, notice_id: str, outcome: str, reason: str | None = None, our_price: float | None = None,
         winning_price: float | None = None, winner: str | None = None, notes: str | None = None) -> None:
    if outcome not in OUTCOMES:
        raise ValueError(f"Unknown outcome: {outcome}")
    if reason and reason not in REASONS[outcome]:
        raise ValueError(f"Unknown reason for {outcome}: {reason}")
    init_db()
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO bid_outcomes (company_id, notice_id, outcome, reason, our_price, winning_price, winner, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(company_id, notice_id) DO UPDATE SET outcome=excluded.outcome, reason=excluded.reason,
                   our_price=excluded.our_price, winning_price=excluded.winning_price, winner=excluded.winner,
                   notes=excluded.notes, decided_at=CURRENT_TIMESTAMP""",
            (company_id, notice_id, outcome, reason, our_price, winning_price,
             (winner or "").strip() or None, (notes or "").strip() or None))


def get(company_id: int, notice_id: str) -> dict | None:
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM bid_outcomes WHERE company_id=? AND notice_id=?",
                           (company_id, notice_id)).fetchone()
    return dict(row) if row else None


def track_record(company_id: int) -> dict:
    """Win rate, money won, results by agency and NAICS, and reasons, from every recorded result."""
    init_db()
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT b.*, o.title, o.agency, o.naics_code FROM bid_outcomes b
               JOIN opportunities o ON o.notice_id = b.notice_id
               WHERE b.company_id = ? ORDER BY b.decided_at DESC""", (company_id,))]
    counts = Counter(r["outcome"] for r in rows)
    decided = counts["Won"] + counts["Lost"]
    by_agency: dict = defaultdict(Counter)
    by_naics: dict = defaultdict(Counter)
    for r in rows:
        dept = department_name((r["agency"] or "").split(".")[0].strip().title()) if r["agency"] else ""
        by_agency[dept or "Unknown"][r["outcome"]] += 1
        by_naics[r["naics_code"] or "Unknown"][r["outcome"]] += 1
    lost_on_price = [r for r in rows if r["outcome"] == "Lost" and r["our_price"] and r["winning_price"]]
    gaps = [(r["our_price"] - r["winning_price"]) / r["winning_price"] for r in lost_on_price if r["winning_price"]]
    return {
        "rows": rows,
        "counts": dict(counts),
        "bids": decided,
        "win_rate": counts["Won"] / decided if decided else None,
        "won_value": sum(r["our_price"] or 0 for r in rows if r["outcome"] == "Won"),
        "by_agency": {k: dict(v) for k, v in by_agency.items()},
        "by_naics": {k: dict(v) for k, v in by_naics.items()},
        "loss_reasons": Counter(r["reason"] for r in rows if r["outcome"] == "Lost" and r["reason"]).most_common(),
        "no_bid_reasons": Counter(r["reason"] for r in rows if r["outcome"] == "No bid" and r["reason"]).most_common(),
        # average of how far above the winning price you were, when you lost and know both prices
        "price_gap": sum(gaps) / len(gaps) if gaps else None,
        "winners": Counter(r["winner"] for r in rows if r["outcome"] == "Lost" and r["winner"]).most_common(5),
    }
