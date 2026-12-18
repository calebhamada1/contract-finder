"""Learn from "Interested" and "Not for me" clicks, in a simple way you can explain.

Every word in the title of a posting you liked counts +1, every word in one you passed on
counts -1; the same for the buying office. A new posting's nudge is the sum of the counts
for its words and office, capped at +/-10 points, with a visible reason.
Saving a posting to the pipeline counts as "Interested". A posting you WON counts three times as much
(WIN_WEIGHT): it's the strongest sign of the work you're good at. Losses don't count against anything,
because losing on price doesn't mean the work was a bad fit.
"""

import re
from collections import Counter

from db import get_conn, init_db

MAX_NUDGE = 10
MIN_NUDGE = 2  # smaller nudges are noise; ignore them
WIN_WEIGHT = 3

# Words too common in postings to tell anything apart.
STOPWORDS = set("""
the and for with from this that into your our their are will shall must any all not
services service support supplies supply contract notice solicitation request requirement
requirements purchase procurement federal government department office agency dept
fy25 fy26 fy27 fy28 base year years option options various new repair maintenance
""".split())


def words(title: str | None) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9]{3,}", (title or "").lower()) if w not in STOPWORDS}


def office(agency: str | None) -> str:
    """The buying office: the last part of SAM's agency path."""
    parts = [p.strip().upper() for p in (agency or "").split(".") if p.strip()]
    return parts[-1] if parts else ""


def set_feedback(company_id: int, notice_id: str, kind: str | None) -> None:
    """Record a click ('interested' / 'not_for_me'), or clear it with kind=None."""
    init_db()
    with get_conn() as conn:
        if kind is None:
            conn.execute("DELETE FROM feedback WHERE company_id=? AND opportunity_id=?", (company_id, notice_id))
        else:
            conn.execute(
                """INSERT INTO feedback (company_id, opportunity_id, kind) VALUES (?, ?, ?)
                   ON CONFLICT(company_id, opportunity_id) DO UPDATE SET kind=excluded.kind, at=CURRENT_TIMESTAMP""",
                (company_id, notice_id, kind))


def not_for_me_ids(company_id: int) -> set[str]:
    init_db()
    with get_conn() as conn:
        return {r[0] for r in conn.execute(
            "SELECT opportunity_id FROM feedback WHERE company_id=? AND kind='not_for_me'", (company_id,))}


def learned_weights(conn, company_id: int) -> tuple[Counter, Counter, set[str]]:
    """(word weights, office weights, notice IDs with feedback) from clicks and the pipeline."""
    rows = conn.execute(
        """SELECT o.notice_id, o.title, o.agency, f.kind FROM feedback f
           JOIN opportunities o ON o.notice_id = f.opportunity_id WHERE f.company_id = ?
           UNION
           SELECT o.notice_id, o.title, o.agency,
                  CASE WHEN p.status = 'Won' THEN 'won' ELSE 'interested' END FROM pipeline p
           JOIN opportunities o ON o.notice_id = p.opportunity_id
           WHERE p.company_id = ? AND p.status NOT IN ('Deleted', 'Archived')
             AND p.opportunity_id NOT IN (SELECT opportunity_id FROM feedback
                                          WHERE company_id = ? AND kind = 'not_for_me')""",
        (company_id, company_id, company_id)).fetchall()
    word_w, office_w, seen = Counter(), Counter(), set()
    # Wins first, so a won posting that was also clicked "Interested" counts as a win.
    for r in sorted(rows, key=lambda r: r["kind"] != "won"):
        if r["notice_id"] in seen:
            continue
        seen.add(r["notice_id"])
        sign = {"won": WIN_WEIGHT, "interested": 1}.get(r["kind"], -1)
        for w in words(r["title"]):
            word_w[w] += sign
        if office(r["agency"]):
            office_w[office(r["agency"])] += sign
    return word_w, office_w, seen


def nudge(opp: dict, learned: tuple[Counter, Counter, set[str]] | None) -> tuple[int, str | None]:
    """Points (-10..+10) and a plain reason, from how this posting resembles past clicks."""
    if not learned:
        return 0, None
    word_w, office_w, seen = learned
    if opp["notice_id"] in seen:
        return 0, None  # don't nudge the posting you clicked on itself
    pts = sum(word_w.get(w, 0) for w in words(opp.get("title"))) + 2 * office_w.get(office(opp.get("agency")), 0)
    pts = max(-MAX_NUDGE, min(MAX_NUDGE, pts))
    if abs(pts) < MIN_NUDGE:
        return 0, None
    if pts > 0:
        return pts, "Similar to postings you marked Interested"
    return pts, "You passed on similar postings"
