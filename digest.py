"""The email digest: your best new matches and what in your pipeline closes this week.

build() gathers the data, render_html() turns it into an email-friendly HTML page (simple
tables and inline styles, since email apps ignore stylesheets), and write_outbox() saves it
to outbox/digest-YYYY-MM-DD.html so you can open it in a browser.

Sending is OFF unless you add an email service key to .env:
  RESEND_API_KEY   (resend.com)   or   SENDGRID_API_KEY (sendgrid.com)
  DIGEST_TO        where to send it, e.g. you@yourcompany.com
  DIGEST_FROM      the sender address your email service allows
  APP_URL          the address of your Contract Finder site, for links (default http://localhost:8765)
Without a key and DIGEST_TO, the digest is only saved to outbox/.
"""

import html
import json
import logging
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import state
from clean import agency_name, tidy_title
from company import load_profile
from config import load_env
from db import get_conn, init_db
from listing import Filters, count_since
from pipeline import ACTIVE
from queries import BIDDABLE_SQL, LATEST_SQL, OPEN_SQL

log = logging.getLogger(__name__)

OUTBOX = Path(__file__).parent / "outbox"
MATCH = 50
HOT = 90          # scores this high are called out in the subject line
MAX_NEW = 10
FREQUENCIES = {"daily": 1, "weekly": 7}
DEFAULT_APP_URL = "http://localhost:8765"


@dataclass
class Digest:
    company: str
    frequency: str
    since: str                       # UTC 'YYYY-MM-DD HH:MM:SS'; matches first seen after this count as new
    new_matches: list = field(default_factory=list)
    new_total: int = 0
    closing: list = field(default_factory=list)
    searches: list = field(default_factory=list)   # (name, new count, search id)
    changes: list = field(default_factory=list)    # amendments to postings in your pipeline
    made_at: str = ""

    @property
    def empty(self) -> bool:
        return not (self.new_matches or self.closing or self.changes or any(n for _, n, _ in self.searches))

    def subject(self) -> str:
        bits = []
        if self.new_total:
            bits.append(f"{self.new_total} new match{'es' if self.new_total != 1 else ''}")
        if self.closing:
            bits.append(f"{len(self.closing)} closing this week")
        if self.changes:
            bits.append(f"{len(self.changes)} change{'s' if len(self.changes) != 1 else ''} to postings you track")
        hot = [o for o in self.new_matches if (o.get("fit_score") or 0) >= HOT]
        if hot:
            bits.insert(0, f"{len(hot)} excellent fit{'s' if len(hot) > 1 else ''} ({HOT}+)")
        return "Contract Finder: " + (", ".join(bits) if bits else "nothing new today")


# ---------- settings ----------

def frequency() -> str:
    f = state.get("digest_frequency", "daily")
    return f if f in FREQUENCIES else "daily"


def enabled() -> bool:
    return state.get("digest_enabled", "1") == "1"


def app_url() -> str:
    load_env()
    return (os.environ.get("APP_URL") or DEFAULT_APP_URL).rstrip("/")


def sender() -> str | None:
    """Which email service is set up ('resend' / 'sendgrid'), or None. Needs DIGEST_TO too."""
    load_env()
    if not os.environ.get("DIGEST_TO"):
        return None
    if os.environ.get("RESEND_API_KEY"):
        return "resend"
    if os.environ.get("SENDGRID_API_KEY"):
        return "sendgrid"
    return None


# ---------- gathering ----------

def _since(freq: str, now: datetime) -> str:
    """New = first seen since the last digest, but never more than the frequency window back."""
    window = (now - timedelta(days=FREQUENCIES[freq])).strftime("%Y-%m-%d %H:%M:%S")
    last = state.get("digest_last_built")
    return max(window, last) if last else window


def build(company_id: int | None = None, freq: str | None = None, now: datetime | None = None) -> Digest | None:
    """Collect what goes in the digest. None if there's no company profile."""
    init_db()
    profile = load_profile()
    if not profile:
        return None
    cid = company_id or profile["id"]
    freq = freq or frequency()
    now = now or datetime.now(timezone.utc)
    since = _since(freq, now)
    d = Digest(company=profile["name"], frequency=freq, since=since, made_at=now.strftime("%Y-%m-%d %H:%M:%S"))
    base = f"""FROM matches m JOIN opportunities o ON o.notice_id = m.opportunity_id
               WHERE m.company_id = ? AND {LATEST_SQL} AND {OPEN_SQL} AND {BIDDABLE_SQL}
                 AND COALESCE(m.eligible, 1) = 1 AND m.hidden_reason IS NULL
                 AND o.notice_id NOT IN (SELECT opportunity_id FROM feedback WHERE kind = 'not_for_me')"""
    with get_conn() as conn:
        d.new_total = conn.execute(f"SELECT COUNT(*) {base} AND m.fit_score >= ? AND o.first_seen_at > ?",
                                   (cid, MATCH, since)).fetchone()[0]
        d.new_matches = [dict(r) for r in conn.execute(
            f"""SELECT o.*, m.fit_score, m.breakdown {base} AND m.fit_score >= ? AND o.first_seen_at > ?
                ORDER BY m.fit_score DESC, o.deadline_utc LIMIT ?""", (cid, MATCH, since, MAX_NEW))]
        marks = ",".join("?" * len(ACTIVE))
        d.closing = [dict(r) for r in conn.execute(
            f"""SELECT o.*, p.status, p.owner, p.due_date FROM pipeline p
                JOIN opportunities o ON o.notice_id = p.opportunity_id
                WHERE p.company_id = ? AND p.status IN ({marks}) AND {OPEN_SQL}
                  AND o.deadline_utc <= datetime(?, '+7 days')
                ORDER BY o.deadline_utc""", (cid, *ACTIVE, now.strftime("%Y-%m-%d %H:%M:%S")))]
    if d.new_matches:
        from ai_briefs import recommendations
        recs = recommendations([o["notice_id"] for o in d.new_matches], cid)
        for o in d.new_matches:
            o["ai"] = recs.get(o["notice_id"])
    import alerts
    d.changes = alerts.tracked_changes(cid, since=since, unseen_only=False, limit=10)
    for s in state.saved_searches(cid):
        if s.get("in_digest"):
            f = Filters(query=s["query"], types=s["filters"].get("types", []), show_ineligible=True)
            d.searches.append((s["name"], count_since(f, cid, since), s["id"]))
    return d


# ---------- rendering ----------

INK, MUTED, LINE, BLUE, BG = "#1b2430", "#5b6675", "#e3e7ee", "#1f6feb", "#f5f7fa"
BID_COLORS = {"Bid": "#1a7f37", "Maybe": "#9a6700", "No bid": "#5b6675"}


def _deadline(o: dict) -> str:
    dl = o.get("deadline_utc")
    if not dl:
        return "No deadline listed"
    when = datetime.strptime(dl, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    days = (when.date() - datetime.now(timezone.utc).date()).days
    left = "today" if days <= 0 else "tomorrow" if days == 1 else f"in {days} days"
    return f"Due {left} ({when.strftime('%b %d').replace(' 0', ' ')})"


def _row(o: dict, url: str, right: str) -> str:
    link = f"{url}/detail?id={html.escape(o['notice_id'])}"
    agency = html.escape(agency_name((o.get("agency") or "").split(".")[0])[:60])
    return (f'<tr><td style="padding:12px 0;border-bottom:1px solid {LINE}">'
            f'<a href="{link}" style="color:{BLUE};font-weight:600;text-decoration:none">'
            f'{html.escape(tidy_title(o.get("title")) or "Untitled posting")}</a>'
            f'<div style="color:{MUTED};font-size:13px;margin-top:3px">{agency} · {html.escape(_deadline(o))}</div></td>'
            f'<td style="padding:12px 0 12px 12px;border-bottom:1px solid {LINE};text-align:right;'
            f'white-space:nowrap;vertical-align:top">{right}</td></tr>')


def render_html(d: Digest, url: str | None = None) -> str:
    url = url or app_url()
    period = "today" if d.frequency == "daily" else "this week"
    parts = [f'<p style="color:{MUTED};margin:0 0 4px">{html.escape(d.company)}</p>'
             f'<h1 style="font-size:22px;margin:0 0 16px;color:{INK}">Your {d.frequency} contract digest</h1>']

    parts.append(f'<h2 style="font-size:16px;margin:24px 0 4px">New matches {period}'
                 f'{f" ({d.new_total})" if d.new_total else ""}</h2>')
    if d.new_matches:
        rows = []
        for o in d.new_matches:
            ai = (f'<div style="font-size:12px;margin-top:4px;color:{BID_COLORS.get(o["ai"], MUTED)}">AI: '
                  f'{html.escape(o["ai"])}</div>') if o.get("ai") else ""
            rows.append(_row(o, url, f'<span style="background:#e8f0fe;color:{BLUE};border-radius:6px;'
                                     f'padding:3px 8px;font-weight:700">{o["fit_score"]}</span>{ai}'))
        parts.append(f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0">{"".join(rows)}</table>')
        if d.new_total > len(d.new_matches):
            parts.append(f'<p><a href="{url}/postings?view=matches" style="color:{BLUE}">See all {d.new_total} '
                         'new matches</a></p>')
    else:
        parts.append(f'<p style="color:{MUTED}">No new matches scored {MATCH}+ {period}.</p>')

    parts.append('<h2 style="font-size:16px;margin:24px 0 4px">In your pipeline, closing this week</h2>')
    if d.closing:
        rows = [_row(o, url, f'<span style="color:{MUTED};font-size:13px">{html.escape(o["status"])}'
                              f'{" · " + html.escape(o["owner"]) if o.get("owner") else ""}</span>')
                for o in d.closing]
        parts.append(f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0">{"".join(rows)}</table>')
    else:
        parts.append(f'<p style="color:{MUTED}">Nothing in your pipeline closes in the next 7 days.</p>')

    if d.changes:
        items = "".join(f'<li style="margin-bottom:6px"><a href="{url}/detail?id={html.escape(c["link_id"])}" '
                        f'style="color:{BLUE}">{html.escape(tidy_title(c["title"]) or "Posting")}</a><br>'
                        f'<span style="color:{MUTED};font-size:13px">{html.escape(c["text"])}</span></li>'
                        for c in d.changes)
        parts.append(f'<h2 style="font-size:16px;margin:24px 0 4px">Changes to postings you\'re tracking</h2>'
                     f'<ul style="padding-left:18px">{items}</ul>')

    if d.searches:
        items = "".join(f'<li><a href="{url}/search?saved={sid}" style="color:{BLUE}">{html.escape(name)}</a>: '
                        f'{n} new</li>' for name, n, sid in d.searches)
        parts.append(f'<h2 style="font-size:16px;margin:24px 0 4px">Saved searches</h2><ul>{items}</ul>')

    parts.append(
        f'<p style="color:{MUTED};font-size:12px;margin-top:32px;border-top:1px solid {LINE};padding-top:12px">'
        f'Scores and AI notes are guides; always read the posting on SAM.gov before you bid.<br>'
        f'You get this {d.frequency}. <a href="{url}/digest" style="color:{MUTED}">Change how often</a> · '
        # Placeholder: a real unsubscribe link needs user accounts (see the roadmap).
        f'<a href="{url}/digest?unsubscribe=1" style="color:{MUTED}">Unsubscribe</a></p>')

    body = "".join(parts)
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<title>{html.escape(d.subject())}</title></head>'
            f'<body style="margin:0;background:{BG};font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;color:{INK}">'
            f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center" '
            f'style="padding:24px 12px"><table role="presentation" width="100%" style="max-width:600px;background:#fff;'
            f'border:1px solid {LINE};border-radius:12px" cellspacing="0" cellpadding="0"><tr><td style="padding:24px">'
            f'{body}</td></tr></table></td></tr></table></body></html>')


def write_outbox(d: Digest, html_text: str, outbox: Path | None = None) -> Path:
    outbox = outbox or OUTBOX
    outbox.mkdir(parents=True, exist_ok=True)
    path = outbox / f"digest-{d.made_at[:10]}.html"
    path.write_text(html_text, encoding="utf-8")
    return path


def outbox_files(outbox: Path | None = None) -> list[Path]:
    outbox = outbox or OUTBOX
    return sorted(outbox.glob("digest-*.html"), reverse=True) if outbox.exists() else []


# ---------- sending (off unless set up) ----------

def _post_json(url: str, headers: dict, body: dict) -> int:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.status


def send(subject: str, html_text: str) -> str:
    """Email the digest if an email service is set up. Returns what happened, in plain words."""
    service = sender()
    if not service:
        return "Not sent: no email service set up (saved to outbox/ only)."
    to = os.environ["DIGEST_TO"]
    frm = os.environ.get("DIGEST_FROM") or "Contract Finder <digest@example.com>"
    try:
        if service == "resend":
            _post_json("https://api.resend.com/emails",
                       {"Authorization": f"Bearer {os.environ['RESEND_API_KEY']}"},
                       {"from": frm, "to": [to], "subject": subject, "html": html_text})
        else:
            _post_json("https://api.sendgrid.com/v3/mail/send",
                       {"Authorization": f"Bearer {os.environ['SENDGRID_API_KEY']}"},
                       {"personalizations": [{"to": [{"email": to}]}], "from": {"email": frm},
                        "subject": subject, "content": [{"type": "text/html", "value": html_text}]})
    except (urllib.error.URLError, OSError) as e:
        log.error("Digest email failed via %s: %s", service, e)
        return f"Not sent: the email service ({service}) gave an error. Details are in logs/app.log."
    return f"Sent to {to} via {service}."


def due(now: datetime | None = None) -> bool:
    """Is a digest due? Daily: once a day. Weekly: on Mondays (or if a week has passed)."""
    if not enabled():
        return False
    now = now or datetime.now(timezone.utc)
    last = state.get("digest_last_built")
    if not last:
        return True
    last_day = date.fromisoformat(last[:10])
    if frequency() == "daily":
        return last_day < now.date()
    return now.date() - last_day >= timedelta(days=7) or (now.weekday() == 0 and last_day < now.date())


def run(send_email: bool = True, now: datetime | None = None, outbox: Path | None = None) -> dict:
    """Build the digest, save it to outbox/, and send it if set up. For the daily job."""
    d = build(now=now)
    if not d:
        return {"status": "No company profile, so no digest."}
    text = render_html(d)
    path = write_outbox(d, text, outbox)
    result = send(d.subject(), text) if send_email else "Not sent (preview only)."
    state.put("digest_last_built", d.made_at)
    return {"status": result, "path": str(path), "new": d.new_total, "closing": len(d.closing)}
