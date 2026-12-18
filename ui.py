"""Display helpers shared by the website pages: the look (CSS), cards, tiles and formatting."""

import html
import json
import re
from datetime import datetime, timezone

import streamlit as st

from clean import SMALL_WORDS, department_name, nice_case, tidy_title  # noqa: F401  (moved to clean.py; kept importable here)
from codes import notice_label
from pipeline import set_status
from scoring import days_until, parse_deadline

DETAIL_PAGE = "views/detail.py"
NOTICE_TYPES = ["Solicitation", "Combined Synopsis/Solicitation", "Presolicitation",
                "Sources Sought", "Special Notice"]

# ---- Look and feel ---------------------------------------------------------
# Colors come from one blue ramp plus neutral grays; status colors are reserved
# for good / warning meaning and always appear with text, never alone.
BLUE = "#257de0"
INK = "#191919"
INK_2 = "#5f6672"
LINE = "#e5e8ee"

CSS = """
<style>
:root { --cf-blue:#257de0; --cf-blue-dark:#1b64be; --cf-blue-soft:#eaf3fe; --cf-ink:#191919;
        --cf-ink-2:#5f6672; --cf-line:#e5e8ee; --cf-plane:#f6f8fb;
        --cf-good:#0b7a1f; --cf-good-soft:#e8f6ea; --cf-warn:#8a5a00; --cf-warn-soft:#fff4dc;
        --cf-bad:#b42324; --cf-bad-soft:#fdecec; }

/* Page frame */
.block-container { padding-top: 2rem; padding-bottom: 4rem; max-width: 1180px; }
h1 { font-size: 1.7rem !important; letter-spacing: -0.01em; }
h2, h3 { letter-spacing: -0.01em; }
footer { visibility: hidden; }

/* Sidebar: small uppercase section labels, like a product nav */
[data-testid="stNavSectionHeader"] { text-transform: uppercase; font-size: 0.68rem !important;
    letter-spacing: 0.08em; color: var(--cf-ink-2) !important; font-weight: 600; }
[data-testid="stSidebarNav"] a { border-radius: 0.45rem; }
[data-testid="stSidebarNav"] a[aria-current="page"] { background: var(--cf-blue-soft); }
[data-testid="stSidebarNav"] a[aria-current="page"] span { color: var(--cf-blue-dark) !important; font-weight: 600; }

/* Page header */
.cf-eyebrow { text-transform: uppercase; letter-spacing: 0.08em; font-size: 0.7rem; font-weight: 600;
    color: var(--cf-ink-2); margin-bottom: 0.15rem; }
.cf-sub { color: var(--cf-ink-2); margin-top: -0.4rem; margin-bottom: 1.2rem; font-size: 0.95rem; }

/* Stat tiles */
[data-testid="stMetric"] { background: #fff; border: 1px solid var(--cf-line); border-radius: 0.7rem;
    padding: 0.85rem 1rem; }
[data-testid="stMetricLabel"] p { color: var(--cf-ink-2); font-size: 0.8rem; font-weight: 500; }
[data-testid="stMetricValue"] { font-size: 1.7rem; font-weight: 600; }

/* Tabs: thin blue underline */
.stTabs [data-baseweb="tab-list"] { gap: 1.4rem; border-bottom: 1px solid var(--cf-line); }
.stTabs [data-baseweb="tab"] { padding: 0.4rem 0.1rem; font-weight: 500; }

/* Posting cards */
[class*="st-key-card_"] { background: #fff; border: 1px solid var(--cf-line); border-radius: 0.8rem;
    padding: 1rem 1.1rem 0.6rem 1.1rem; transition: box-shadow 0.15s, border-color 0.15s; }
[class*="st-key-card_"]:hover { border-color: #cfd6e2; box-shadow: 0 2px 10px rgba(16,24,40,0.06); }
.cf-head { display: flex; gap: 0.9rem; align-items: flex-start; }
.cf-score { flex: 0 0 auto; min-width: 2.7rem; height: 2.7rem; border-radius: 0.6rem; display: flex;
    align-items: center; justify-content: center; font-weight: 700; font-size: 1.05rem; }
.cf-score.high { background: var(--cf-good-soft); color: var(--cf-good); }
.cf-score.mid  { background: var(--cf-warn-soft); color: var(--cf-warn); }
.cf-score.low  { background: #f0f2f5; color: var(--cf-ink-2); }
.cf-main { flex: 1 1 auto; min-width: 0; }
a.cf-title { color: var(--cf-ink) !important; font-weight: 600; font-size: 1.02rem; line-height: 1.35;
    text-decoration: none; }
a.cf-title:hover { color: var(--cf-blue-dark) !important; text-decoration: underline; }
.cf-meta { color: var(--cf-ink-2); font-size: 0.83rem; margin-top: 0.2rem; }
.cf-meta a { color: var(--cf-ink-2) !important; }
.cf-due { flex: 0 0 auto; font-size: 0.78rem; font-weight: 600; padding: 0.25rem 0.6rem; border-radius: 999px;
    background: #f0f2f5; color: var(--cf-ink-2); white-space: nowrap; }
.cf-due.soon { background: var(--cf-bad-soft); color: var(--cf-bad); }
.cf-chips { display: flex; flex-wrap: wrap; gap: 0.35rem; margin: 0.7rem 0 0.2rem 3.6rem; }
.cf-chip { font-size: 0.76rem; padding: 0.18rem 0.55rem; border-radius: 999px; border: 1px solid transparent; }
.cf-chip.good { background: var(--cf-good-soft); color: var(--cf-good); }
.cf-chip.warn { background: var(--cf-warn-soft); color: var(--cf-warn); }
.cf-chip.info { background: var(--cf-blue-soft); color: var(--cf-blue-dark); }
.cf-ai { margin: 0.55rem 0 0.1rem 3.6rem; font-size: 0.88rem; color: var(--cf-ink); }
.cf-verdict { font-size: 0.72rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
    padding: 0.12rem 0.45rem; border-radius: 0.35rem; margin-right: 0.35rem; }
.cf-verdict.v-good { background: var(--cf-good-soft); color: var(--cf-good); }
.cf-verdict.v-maybe { background: var(--cf-warn-soft); color: var(--cf-warn); }
.cf-verdict.v-skip { background: #f0f2f5; color: var(--cf-ink-2); }
[class*="st-key-actions_"] { margin-left: 3.6rem; margin-top: 0.35rem; }
[class*="st-key-actions_"] > div { width: auto !important; flex: 0 0 auto !important; }
[class*="st-key-card_"] .stButton button { padding: 0.15rem 0.7rem; min-height: 0; font-size: 0.82rem; }
.cf-status { display: inline-block; font-size: 0.78rem; font-weight: 600; padding: 0.2rem 0.6rem;
    border-radius: 999px; background: var(--cf-blue-soft); color: var(--cf-blue-dark); margin-top: 0.3rem; }

/* Key facts grid on the posting page */
.cf-facts { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 0.6rem; }
.cf-fact { border: 1px solid var(--cf-line); border-radius: 0.6rem; padding: 0.6rem 0.8rem; background: #fff; }
.cf-fact .k { font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--cf-ink-2);
    font-weight: 600; }
.cf-fact .v { font-size: 0.92rem; margin-top: 0.15rem; }

/* Badges: green = eligible/strong, amber = closing soon, gray = closed, red text = due in 3 days or less */
.cf-badge { display: inline-block; font-size: 0.72rem; font-weight: 600; padding: 0.12rem 0.5rem;
    border-radius: 999px; margin-right: 0.3rem; white-space: nowrap; vertical-align: middle; line-height: 1.4; }
.cf-badge.green { background: var(--cf-good-soft); color: var(--cf-good); }
.cf-badge.amber { background: var(--cf-warn-soft); color: var(--cf-warn); }
.cf-badge.gray  { background: #f0f2f5; color: var(--cf-ink-2); }
.cf-badge.red   { background: var(--cf-bad-soft); color: var(--cf-bad); }
.cf-badge.blue  { background: var(--cf-blue-soft); color: var(--cf-blue-dark); }
.cf-badge.outline { background: #fff; border: 1px solid var(--cf-line); color: var(--cf-ink-2); font-weight: 500; }
.cf-badges { margin-top: 0.35rem; }
.cf-due.warn { background: var(--cf-warn-soft); color: var(--cf-warn); }
.cf-due.urgent { background: var(--cf-warn-soft); color: var(--cf-bad); }
.cf-due.closed { background: #f0f2f5; color: var(--cf-ink-2); }

/* Compact list rows */
[class*="st-key-row_"] { background: #fff; border: 1px solid var(--cf-line); border-radius: 0.7rem;
    padding: 0.7rem 0.9rem 0.45rem 0.9rem; }
[class*="st-key-row_"]:hover { border-color: #cfd6e2; }
[class*="st-key-row_"] .stButton button { padding: 0.1rem 0.6rem; min-height: 0; font-size: 0.8rem; }

/* Results header and filter chips */
.cf-results { color: var(--cf-ink-2); font-size: 0.88rem; }
.cf-results b { color: var(--cf-ink); }
[class*="st-key-chips"] .stButton button { padding: 0.05rem 0.55rem; min-height: 0; font-size: 0.78rem;
    border-radius: 999px; background: var(--cf-blue-soft); color: var(--cf-blue-dark); border: none; }

/* Section titles on the dashboard */
.cf-section { font-weight: 600; font-size: 1.02rem; margin: 0.4rem 0 0.4rem 0; }
.cf-section .cf-count { color: var(--cf-ink-2); font-weight: 500; margin-left: 0.3rem; }
.cf-empty { color: var(--cf-ink-2); font-size: 0.9rem; padding: 0.9rem 1rem; border: 1px dashed var(--cf-line);
    border-radius: 0.7rem; background: var(--cf-plane); }
.cf-banner { background: var(--cf-blue-soft); color: var(--cf-blue-dark); border-radius: 0.7rem;
    padding: 0.6rem 0.9rem; font-weight: 500; margin-bottom: 0.8rem; }
.cf-mini { font-size: 0.86rem; line-height: 1.35; padding: 0.45rem 0; border-bottom: 1px solid var(--cf-line); }
.cf-mini:last-child { border-bottom: none; }
.cf-mini a.cf-title { font-size: 0.88rem; font-weight: 600; }
.cf-mini .cf-due { font-size: 0.7rem; padding: 0.1rem 0.45rem; margin-left: 0.2rem; }
.cf-mini .cf-meta { font-size: 0.76rem; }
.cf-counts { display: flex; gap: 0.5rem; }
.cf-counts div { flex: 1; text-align: center; border: 1px solid var(--cf-line); border-radius: 0.6rem; padding: 0.45rem 0.2rem; }
.cf-counts b { display: block; font-size: 1.3rem; }
.cf-counts span { font-size: 0.74rem; color: var(--cf-ink-2); }

/* Right rail on the posting page */
.cf-rail-score { font-size: 2.4rem; font-weight: 700; line-height: 1; }
.cf-rail-label { color: var(--cf-ink-2); font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.06em;
    font-weight: 600; }
.cf-countdown { font-size: 1.15rem; font-weight: 600; }
.cf-ai-label { font-size: 0.72rem; font-weight: 700; color: var(--cf-blue-dark); text-transform: uppercase;
    letter-spacing: 0.06em; }
mark { background: #fff1b8; padding: 0 0.1rem; border-radius: 0.2rem; }

/* Footer */
.cf-footer { margin-top: 3rem; padding-top: 0.9rem; border-top: 1px solid var(--cf-line); color: var(--cf-ink-2);
    font-size: 0.8rem; }
.cf-footer a { color: var(--cf-ink-2) !important; }

/* Number tiles (HTML, so they can sit 2-up on phones) */
.cf-tiles { display: grid; grid-template-columns: repeat(var(--cols, 4), 1fr); gap: 0.75rem; margin-bottom: 0.4rem; }
.cf-tile { background: #fff; border: 1px solid var(--cf-line); border-radius: 0.7rem; padding: 0.8rem 1rem; }
.cf-tile .k { color: var(--cf-ink-2); font-size: 0.8rem; font-weight: 500; }
.cf-tile .v { font-size: 1.7rem; font-weight: 600; line-height: 1.2; margin-top: 0.15rem; }
.cf-tile.accent .v { color: var(--cf-blue-dark); }

/* Phones: let card parts wrap instead of squeezing */
@media (max-width: 640px) {
  .block-container { padding-left: 1rem; padding-right: 1rem; padding-top: 1.2rem; }
  h1 { font-size: 1.35rem !important; }
  .cf-tiles { grid-template-columns: repeat(2, 1fr); gap: 0.5rem; }
  /* Posting page: show the right rail (score, deadline, actions) before the tabs */
  .st-key-detail_cols > div > [data-testid="stHorizontalBlock"] { flex-wrap: wrap-reverse !important; }
  .st-key-detail_cols .cf-facts { grid-template-columns: 1fr 1fr !important; }
  .cf-tile { padding: 0.6rem 0.75rem; }
  .cf-tile .v { font-size: 1.35rem; }
  .cf-head { flex-wrap: wrap; gap: 0.6rem; }
  .cf-main { flex: 1 1 calc(100% - 3.4rem); }
  .cf-head .cf-due { order: 3; margin-left: 3.3rem; }
  .cf-chips, .cf-ai, [class*="st-key-actions_"] { margin-left: 0 !important; }
  [data-testid="stMetricValue"] { font-size: 1.35rem; }
  .cf-rail-score { font-size: 2rem; }
}
</style>
"""


def apply_style() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def page_header(title: str, subtitle: str | None = None, eyebrow: str | None = None) -> None:
    if eyebrow:
        st.markdown(f'<div class="cf-eyebrow">{html.escape(eyebrow)}</div>', unsafe_allow_html=True)
    st.title(title)
    if subtitle:
        st.markdown(f'<div class="cf-sub">{subtitle}</div>', unsafe_allow_html=True)


# ---- Formatting ------------------------------------------------------------
def score_badge(score) -> str:
    """Markdown badge, for places that use Streamlit markdown."""
    if score is None:
        return ":gray-background[**–**]"
    color = "green" if score >= 70 else "orange" if score >= 50 else "gray"
    return f":{color}-background[**{score}**]"


def score_class(score) -> str:
    if score is None:
        return "low"
    return "high" if score >= 70 else "mid" if score >= 50 else "low"


def deadline_text(text: str | None) -> str:
    dt = parse_deadline(text)
    if not dt:
        return "No deadline listed"
    days = days_until(dt, datetime.now(timezone.utc))
    when = dt.strftime("%b %d, %Y").replace(" 0", " ")
    if days < 0:
        return f"Was due {when}"
    left = "less than a day left" if days == 0 else f"{days} day{'s' if days != 1 else ''} left"
    return f"Due {when} ({left})"


def deadline_pill(text: str | None) -> str:
    dt = parse_deadline(text)
    if not dt:
        return '<span class="cf-due">No deadline</span>'
    days = days_until(dt, datetime.now(timezone.utc))
    when = dt.strftime("%b %d").replace(" 0", " ")
    if days < 0:
        return f'<span class="cf-due closed">Closed {when}</span>'
    left = "today" if days == 0 else f"{days}d left"
    cls = " urgent" if days <= 3 else " warn" if days < 7 else ""
    return f'<span class="cf-due{cls}">Due {when} · {left}</span>'


def short_date(text: str | None) -> str:
    dt = parse_deadline(text)
    return dt.strftime("%Y-%m-%d") if dt else ""


def where(opp) -> str:
    city = opp["pop_city"] if opp["pop_city"] and not opp["pop_city"].strip().isdigit() else None
    parts = [nice_case(city) if city else None, opp["pop_state"]]  # SAM sometimes puts "0" as the city
    parts = [p for p in parts if p]
    return ", ".join(parts) if parts else "Location not listed"


def agency_parts(opp) -> list[str]:
    """'DEPT OF DEFENSE.DEPT OF THE NAVY.NAVSEA' -> ['Dept of Defense', 'Dept of the Navy', 'Navsea']"""
    return [nice_case(p) for p in (opp["agency"] or "").split(".") if p.strip()]


def _core(name: str) -> str:
    """'Department of Commerce' and 'Dept of Commerce Pto' both -> 'commerce...' (for repeat checks)."""
    return re.sub(r"^(department|dept)( of( the)?)? ", "", name.lower())


def agency_short(opp) -> str:
    parts = agency_parts(opp)
    if not parts:
        return "Unknown agency"
    first, last = department_name(parts[0]), parts[-1]
    # Skip the office when it just repeats the department ("Court Services..." > "Court Services...").
    if len(parts) == 1 or _core(last).split()[:1] == _core(first).split()[:1]:
        return first
    return f"{first} › {last}"


def is_warning(reason: str) -> bool:
    return ("don't qualify" in reason or "outside" in reason or "soon" in reason
            or "passed" in reason or reason.startswith("Sole-source"))


def reason_lines(reasons_json: str | None) -> str:
    """Reasons as markdown lines with icons (used on the posting page)."""
    lines = []
    for reason in json.loads(reasons_json or "[]"):
        icon = ":material/warning:" if is_warning(reason) else ":material/check_circle:"
        color = "orange" if is_warning(reason) else "green"
        lines.append(f":{color}[{icon}] {reason}")
    return "  \n".join(lines)


def reason_chips(reasons_json: str | None) -> str:
    chips = []
    for reason in json.loads(reasons_json or "[]"):
        # Shorten the long sole-source sentence for the card; the posting page shows it in full.
        text = "Sole-source notice" if reason.startswith("Sole-source") else reason
        cls = "warn" if is_warning(reason) else "good"
        chips.append(f'<span class="cf-chip {cls}">{html.escape(text)}</span>')
    return f'<div class="cf-chips">{"".join(chips)}</div>' if chips else ""


def first_sentence(text: str, limit: int = 220) -> str:
    """First sentence of a summary, for cards (the posting page shows it all)."""
    m = re.match(r"(.+?[.!?])(\s|$)", text.strip())
    out = m.group(1) if m else text.strip()
    return out if len(out) <= limit else out[:limit].rsplit(" ", 1)[0] + "…"


VERDICT_CLASS = {"Worth a close look": "v-good", "Maybe": "v-maybe", "Probably skip": "v-skip"}


def status_badge(status: str) -> str:
    color = {"Won": "green", "Lost": "red", "Bidding": "blue", "Pending": "orange"}.get(status, "violet")
    return f":{color}-badge[{status}]"


# ---- Badges --------------------------------------------------------------------
def badge(text: str, kind: str = "gray", tip: str | None = None) -> str:
    """Small colored label. kind: green, amber, gray, red, blue, outline."""
    t = f' title="{html.escape(tip)}"' if tip else ""
    return f'<span class="cf-badge {kind}"{t}>{html.escape(text)}</span>'


def _short_set_aside(opp) -> str:
    from company import CODE_TO_CERT
    from scoring import SHORT_CERT
    code = opp["set_aside_code"]
    return SHORT_CERT.get(CODE_TO_CERT.get(code), None) or (opp["set_aside"] or code or "")


def is_closed(opp) -> bool:
    d = parse_deadline(opp["response_deadline"])
    return (opp["active"] or "Yes") == "No" or bool(d and d < datetime.now(timezone.utc))


def _get(opp, key):
    try:
        return opp[key]
    except (KeyError, IndexError):
        return None


def posting_badges(opp, prev_visit: str | None = None) -> str:
    """New / Updated, eligibility and set-aside, notice type, closed."""
    out = []
    first_seen, updated = _get(opp, "first_seen_at"), _get(opp, "updated_at")
    if prev_visit and first_seen and first_seen > prev_visit:
        out.append(badge("New", "blue", "Arrived since your last visit"))
    elif prev_visit and updated and updated > prev_visit:
        out.append(badge("Updated", "blue", "Changed since your last visit"))
    if is_closed(opp):
        out.append(badge("Closed", "gray"))
    if _get(opp, "eligible") == 0:
        out.append(badge("Not eligible", "red", _get(opp, "ineligible_reason")))
    code = opp["set_aside_code"]
    if code and code != "NONE":
        if _get(opp, "eligible") != 0:
            name = _short_set_aside(opp)
            out.append(badge(f"{name[:1].upper()}{name[1:]} set-aside", "green", opp["set_aside"]))
    else:
        out.append(badge("Open to all", "outline", "No set-aside: any business can bid"))
    out.append(badge(notice_label(opp["notice_type"]), "outline", opp["notice_type"]))
    return f'<div class="cf-badges">{"".join(out)}</div>'


def breakdown_chips(opp, ups: int = 3, downs: int = 2) -> str:
    """What raised the score (green) and what lowered it (amber)."""
    raw = _get(opp, "breakdown")
    if not raw:
        return reason_chips(_get(opp, "reasons"))
    try:
        bd = json.loads(raw)
    except json.JSONDecodeError:
        return ""
    # The set-aside badge already says "Open to all" / "X set-aside", so skip those lines here.
    shown = [u for u in bd.get("ups", []) if not u.startswith(("Open to all", "Set aside for"))]
    chips = [f'<span class="cf-chip good">{html.escape(u)}</span>' for u in shown[:ups]]
    for d in bd.get("downs", [])[:downs]:
        text = "Sole-source notice" if d.startswith("Sole-source") else d
        chips.append(f'<span class="cf-chip warn">{html.escape(text)}</span>')
    return f'<div class="cf-chips">{"".join(chips)}</div>' if chips else ""


def highlight(text: str, words: list[str] | None) -> str:
    """HTML-escape text and wrap each search word in <mark>."""
    out = html.escape(text or "")
    for w in sorted(words or [], key=len, reverse=True):
        if w.strip():
            out = re.sub(f"({re.escape(html.escape(w))})", r"<mark>\1</mark>", out, flags=re.IGNORECASE)
    return out


# ---- Quick actions (one click, a toast, no page jump) ----------------------------
def quick_save(company_id: int, notice_id: str) -> None:
    from feedback import set_feedback
    set_status(company_id, notice_id, "Interested")
    set_feedback(company_id, notice_id, "interested")
    st.toast("Saved to your pipeline as Interested.", icon=":material/bookmark_added:")


def quick_not_for_me(company_id: int, notice_id: str) -> None:
    from feedback import set_feedback
    from scoring import score_all
    set_feedback(company_id, notice_id, "not_for_me")
    score_all()  # nudges similar postings down (takes a fraction of a second)
    st.toast("Hidden. You'll see fewer postings like this.", icon=":material/visibility_off:")


def quick_undo_hide(company_id: int, notice_id: str) -> None:
    from feedback import set_feedback
    from scoring import score_all
    set_feedback(company_id, notice_id, None)
    score_all()
    st.toast("Showing this posting again.", icon=":material/visibility:")


def card_actions(opp, company_id: int | None, status: str | None, key: str) -> None:
    nid = opp["notice_id"]
    with st.container(horizontal=True, gap="small", key=f"actions_{key}"):
        if company_id is not None:
            if status:
                st.markdown(f'<span class="cf-status">In pipeline · {html.escape(status)}</span>',
                            unsafe_allow_html=True)
            else:
                st.button("Save", key=f"save_{key}", icon=":material/bookmark_add:",
                          help="Track this posting on the Pipeline page", on_click=quick_save, args=(company_id, nid))
                st.button("Not for me", key=f"nfm_{key}", icon=":material/thumb_down:",
                          help="Hide it and show fewer like it", on_click=quick_not_for_me, args=(company_id, nid))
        st.page_link(DETAIL_PAGE, label="Open", icon=":material/arrow_forward:", query_params={"id": nid})


# ---- Posting card ------------------------------------------------------------
BID_CLASS = {"Bid": "v-good", "Maybe": "v-maybe", "No bid": "v-skip"}


def render_card(opp, extra_line: str | None = None, company_id: int | None = None,
                status: str | None = None, prev_visit: str | None = None, words: list[str] | None = None,
                compact: bool = False, key_prefix: str = "") -> None:
    """One posting as a card: score, title (opens the posting page), facts, badges, reasons, AI verdict.

    Pass company_id to show the quick actions (Save, Not for me). compact=True drops the reason
    chips and AI line, for long lists. words highlights search terms in the title.
    """
    nid = opp["notice_id"]
    key = f"{key_prefix}{nid}"
    score = opp["fit_score"]
    title = highlight(tidy_title(opp["title"]) or "Untitled posting", words)
    from history import ago
    posted = f"Posted {ago(opp['posted_date'])}" if opp["posted_date"] else ""
    meta = " · ".join(html.escape(x) for x in [agency_short(opp), where(opp), posted] if x)

    ai_html = ""
    if not compact and _get(opp, "key_facts"):
        try:
            ai = json.loads(opp["key_facts"])
            ai_html = (f'<div class="cf-ai"><span class="cf-verdict {VERDICT_CLASS.get(ai["verdict"], "v-skip")}">'
                       f'{html.escape(ai["verdict"])}</span>{html.escape(first_sentence(ai["summary"]))}</div>')
        except (json.JSONDecodeError, KeyError, TypeError):
            pass
    if not compact and not ai_html:
        from ai_briefs import latest  # here, not at the top: ai_briefs imports ui
        brief = latest(nid, "brief", company_id)
        if brief:
            rec = brief["bid"]["recommendation"]
            ai_html = (f'<div class="cf-ai"><span class="cf-verdict {BID_CLASS.get(rec, "v-skip")}">AI: '
                       f'{html.escape(rec)}</span>{html.escape(brief["summary_lines"][0])}</div>')

    extra_html = f'<div class="cf-chips"><span class="cf-chip info">{html.escape(extra_line)}</span></div>' \
        if extra_line else ""
    chips = "" if compact else breakdown_chips(opp)

    with st.container(key=f"{'row' if compact else 'card'}_{key}"):
        st.markdown(
            f'<div class="cf-head">'
            f'<div class="cf-score {score_class(score)}">{score if score is not None else "–"}</div>'
            f'<div class="cf-main"><a class="cf-title" href="detail?id={nid}" target="_self">{title}</a>'
            f'<div class="cf-meta">{meta}</div>{posting_badges(opp, prev_visit)}</div>'
            f'{deadline_pill(opp["response_deadline"])}</div>'
            f'{extra_html}{chips}{ai_html}',
            unsafe_allow_html=True,
        )
        card_actions(opp, company_id, status, key)


def tiles(items: list[tuple[str, str, str | None]], accent_first: bool = False) -> None:
    """A row of number tiles: (label, value, hover help). Two per row on phones."""
    cells = []
    for i, (label, value, tip) in enumerate(items):
        t = f' title="{html.escape(tip)}"' if tip else ""
        cls = "cf-tile accent" if accent_first and i == 0 else "cf-tile"
        cells.append(f'<div class="{cls}"{t}><div class="k">{html.escape(label)}</div>'
                     f'<div class="v">{html.escape(str(value))}</div></div>')
    st.markdown(f'<div class="cf-tiles" style="--cols:{len(items)}">{"".join(cells)}</div>', unsafe_allow_html=True)


def results_header(start: int, end: int, total: int, noun: str = "postings") -> None:
    if total == 0:
        return
    st.markdown(f'<div class="cf-results">Showing <b>{start:,}–{end:,}</b> of <b>{total:,}</b> {noun}</div>',
                unsafe_allow_html=True)


def filter_chips(chips: list[tuple[str, str, object]], on_clear_all=None) -> None:
    """Active filters as removable chips. Each chip: (label, session_state key, value meaning 'off')."""
    if not chips:
        return

    def clear(key, off):
        st.session_state[key] = off

    def clear_all():
        for _, k, off in chips:
            st.session_state[k] = off
        if on_clear_all:
            on_clear_all()

    with st.container(horizontal=True, gap="small", key="chips"):
        for i, (label, k, off) in enumerate(chips):
            st.button(f"{label}  ✕", key=f"chip_{i}_{k}", on_click=clear, args=(k, off),
                      help="Remove this filter")
        st.button("Clear all", key="chip_clear_all", type="tertiary", on_click=clear_all)


def empty_state(message: str, link_page: str | None = None, link_label: str | None = None,
                icon: str = ":material/arrow_forward:") -> None:
    st.markdown(f'<div class="cf-empty">{message}</div>', unsafe_allow_html=True)
    if link_page:
        st.page_link(link_page, label=link_label or "Go", icon=icon)


def section(title: str, count: int | None = None) -> None:
    c = f'<span class="cf-count">{count:,}</span>' if count is not None else ""
    st.markdown(f'<div class="cf-section">{html.escape(title)}{c}</div>', unsafe_allow_html=True)


def footer() -> None:
    """Trust footer on every page: where the data comes from and when it was updated."""
    from db import get_conn, init_db
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT MAX(pulled_at) FROM pull_log WHERE fetched IS NOT NULL").fetchone()
    when = "never"
    if row and row[0]:
        dt = datetime.fromisoformat(row[0]).replace(tzinfo=timezone.utc).astimezone()
        when = dt.strftime("%b %d, %Y at %I:%M %p").replace(" 0", " ")
    st.markdown(
        f'<div class="cf-footer">Data from <a href="https://sam.gov" target="_blank">SAM.gov</a> · '
        f'last updated {when} · Not a government website · '
        f'<a href="how_scoring_works" target="_self">How the score works</a> · '
        f'<a href="about" target="_self">About</a></div>',
        unsafe_allow_html=True)
    with st.popover("Send feedback", icon=":material/feedback:", type="tertiary"):
        with st.form("feedback_form", clear_on_submit=True, border=False):
            note = st.text_area("What's confusing, missing or wrong?", height=100)
            if st.form_submit_button("Save feedback") and note.strip():
                import state
                state.save_feedback(st.session_state.get("last_page", ""), note)
                st.toast("Thanks! Saved on this computer.", icon=":material/check:")


def clean_description(text: str) -> str:
    """SAM descriptions are often HTML. Turn them into readable plain text."""
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "• ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()
