"""Display helpers shared by the website pages: the look (CSS), cards, tiles and formatting."""

import html
import json
import re
from datetime import datetime, timezone

import streamlit as st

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
SMALL_WORDS = {"of", "the", "and", "for", "on", "in", "to", "at", "a", "an"}


def nice_case(text: str) -> str:
    """'DEPT OF THE NAVY' -> 'Dept of the Navy' (title case that keeps small words small)."""
    words = text.strip().title().split()
    return " ".join(w.lower() if i and w.lower() in SMALL_WORDS else w for i, w in enumerate(words))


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
        return f'<span class="cf-due">Closed {when}</span>'
    left = "today" if days == 0 else f"{days}d left"
    soon = " soon" if days <= 3 else ""
    return f'<span class="cf-due{soon}">Due {when} · {left}</span>'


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


def agency_short(opp) -> str:
    parts = agency_parts(opp)
    if not parts:
        return "Unknown agency"
    first, last = parts[0], parts[-1]
    # Skip the office when it just repeats the department ("Court Services..." > "Court Services...").
    if len(parts) == 1 or last.split()[0].lower() == first.split()[0].lower():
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


# ---- Posting card ------------------------------------------------------------
def render_card(opp, extra_line: str | None = None, company_id: int | None = None,
                status: str | None = None) -> None:
    """One posting as a card: score, title (opens the posting page), facts, reason chips, AI verdict.

    Pass company_id to show a "Save to pipeline" button (or the status, if already saved).
    """
    nid = opp["notice_id"]
    score = opp["fit_score"]
    title = html.escape(opp["title"] or "Untitled posting")
    meta = " · ".join(html.escape(x) for x in [
        agency_short(opp), opp["notice_type"] or "", f"NAICS {opp['naics_code'] or 'n/a'}", where(opp)] if x)

    ai_html = ""
    if opp["key_facts"]:
        try:
            ai = json.loads(opp["key_facts"])
            ai_html = (f'<div class="cf-ai"><span class="cf-verdict {VERDICT_CLASS.get(ai["verdict"], "v-skip")}">'
                       f'{html.escape(ai["verdict"])}</span>{html.escape(first_sentence(ai["summary"]))}</div>')
        except (json.JSONDecodeError, KeyError):
            pass

    extra_html = f'<div class="cf-chips"><span class="cf-chip info">{html.escape(extra_line)}</span></div>' \
        if extra_line else ""

    with st.container(key=f"card_{nid}"):
        st.markdown(
            f'<div class="cf-head">'
            f'<div class="cf-score {score_class(score)}">{score if score is not None else "–"}</div>'
            f'<div class="cf-main"><a class="cf-title" href="detail?id={nid}" target="_self">{title}</a>'
            f'<div class="cf-meta">{meta}</div></div>'
            f'{deadline_pill(opp["response_deadline"])}</div>'
            f'{extra_html}{reason_chips(opp["reasons"])}{ai_html}',
            unsafe_allow_html=True,
        )
        with st.container(horizontal=True, gap="small", key=f"actions_{nid}"):
            if company_id is not None:
                if status:
                    st.markdown(f'<span class="cf-status">In pipeline · {html.escape(status)}</span>',
                                unsafe_allow_html=True)
                else:
                    st.button("Save to pipeline", key=f"save_{nid}", icon=":material/bookmark_add:",
                              help="Track this posting on the Pipeline page as Interested",
                              on_click=set_status, args=(company_id, nid, "Interested"))
            st.link_button("SAM.gov", opp["sam_link"], icon=":material/open_in_new:", type="tertiary")


def clean_description(text: str) -> str:
    """SAM descriptions are often HTML. Turn them into readable plain text."""
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "• ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()
