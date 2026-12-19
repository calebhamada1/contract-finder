"""The posting page: everything about one posting, in two columns.

Left: tabs for Overview (AI summary, why it fits, contacts), Checklist, Compliance, Ask, Description,
Attachments, History and Competition (incumbent, who wins this work, past awards at the agency). Right rail: score, deadline countdown, key facts and actions.
Nothing paid runs on page load; summaries and descriptions only run when you click.
"""

import html
import json
import re
from datetime import date, datetime, timezone

import streamlit as st

import history as amendments  # "history" is taken by pipeline.history below
import ai_briefs
import attachments
import compliance
import outcomes
import qa
from ai import SummaryError, saved_summary, summarize
from clean import department_name, dollar_amounts, money
from codes import naics_label, notice_help, notice_label, psc_label, set_aside_name
from company import load_profile
from db import get_conn
from feedback import not_for_me_ids
from pipeline import STATUS_ICONS, STATUSES, get_entry, history, set_details, set_notes, set_status
from sam_pull import NO_DESCRIPTION, SamError, fetch_description
from scoring import QTY_PATTERN, days_until, parse_deadline, score_all
from ui import (agency_parts, clean_description, deadline_text, is_closed, page_header, posting_badges,
                quick_not_for_me, quick_save, quick_undo_hide, reason_lines, score_class, short_date, tidy_title,
                where)

notice_id = st.query_params.get("id")
st.page_link("views/matches.py", label="Back to matches", icon=":material/arrow_back:")
if not notice_id:
    st.info("Pick a posting from Today's Matches, All Postings or Search to see its details.")
    st.stop()

profile = load_profile()
cid = profile["id"] if profile else None
with get_conn() as conn:
    opp = conn.execute(
        """SELECT o.*, m.fit_score, m.reasons, m.breakdown, m.eligible, m.ineligible_reason, m.hidden_reason
           FROM opportunities o
           LEFT JOIN matches m ON m.opportunity_id = o.notice_id AND m.company_id = ?
           WHERE o.notice_id = ?""",
        (cid or -1, notice_id),
    ).fetchone()
    if opp:
        changes = amendments.for_posting(conn, notice_id, opp["solicitation_key"])
        versions = amendments.versions(conn, opp["solicitation_key"])

if not opp:
    st.error("That posting isn't in the database. It may have been removed; try Search.")
    st.stop()

raw = json.loads(opp["raw_json"] or "{}")
description = opp["description"]
text_for_facts = clean_description(description) if description and description != NO_DESCRIPTION else ""

# ---- Header ----------------------------------------------------------------
agency = []
for part in [department_name(p) for p in agency_parts(opp)]:  # drop offices that repeat the level above
    if not agency or part.split()[0].lower() != agency[-1].split()[0].lower():
        agency.append(part)
page_header(tidy_title(opp["title"]) or "Untitled posting", html.escape(" › ".join(agency) or "Unknown agency"),
            eyebrow=f"{notice_label(opp['notice_type'])} · {where(opp)}")
st.markdown(posting_badges(opp, st.session_state.get("prev_visit")), unsafe_allow_html=True)

newest = next((v for v in versions if v["is_latest"]), None)
if newest and newest["notice_id"] != notice_id:
    st.warning("This is an older version of the posting. A newer version was posted.", icon=":material/history:")
    st.page_link("views/detail.py", label="Open the newest version", icon=":material/arrow_forward:",
                 query_params={"id": newest["notice_id"]})
elif changes:
    st.info(f"**Updated {amendments.ago(changes[0]['changed_at'])}:** {amendments.headline(changes)}",
            icon=":material/update:")
if opp["notice_type"] and notice_help(opp["notice_type"]):
    st.caption(notice_help(opp["notice_type"]))

with st.container(key="detail_cols"):  # the key lets CSS put the rail first on phones
    main, rail = st.columns([2.2, 1], gap="large")

# ============================ Right rail ======================================

def result_form(outcome: str) -> None:
    """Record what happened (Won / Lost / No bid). Feeds the track record on the Pipeline page."""
    saved = outcomes.get(cid, notice_id) or {}
    title = {"Won": "You won: record it", "Lost": "Record what happened", "No bid": "Why didn't you bid?"}[outcome]
    with st.expander(f":material/emoji_events: {title}" if outcome == "Won" else title,
                     expanded=not saved or saved.get("outcome") != outcome):
        with st.form(f"result_{notice_id}", border=False):
            reasons = outcomes.REASONS[outcome]
            old_reason = saved.get("reason") if saved.get("outcome") == outcome else None
            reason = st.selectbox("Main reason", reasons, index=reasons.index(old_reason) if old_reason in reasons
                                  else None, placeholder="Pick one")
            our = won_by = their = None
            if outcome in ("Won", "Lost"):   # stacked, not side by side: the side panel is narrow
                our = st.number_input("Your price ($)", min_value=0.0, step=1000.0, format="%.0f",
                                      value=saved.get("our_price"))
                if outcome == "Lost":
                    their = st.number_input("Winning price ($)", min_value=0.0, step=1000.0, format="%.0f",
                                            value=saved.get("winning_price"))
                    won_by = st.text_input("Who won", value=saved.get("winner") or "",
                                           placeholder="From the award notice or debrief")
            notes = st.text_area("What you learned", value=saved.get("notes") or "", height=70,
                                 placeholder="Debrief notes, what to do differently next time...")
            if st.form_submit_button("Save result", width="stretch"):
                outcomes.save(cid, notice_id, outcome, reason, our or None, their or None, won_by, notes)
                score_all()   # wins teach the score which work you're good at
                st.toast("Result saved.", icon=":material/check:")
                st.rerun()


with rail:
    with st.container(border=True):
        if opp["fit_score"] is not None:
            st.markdown(f'<div class="cf-rail-label">Fit for {html.escape(profile["name"])}</div>'
                        f'<div class="cf-rail-score cf-score {score_class(opp["fit_score"])}" '
                        f'style="display:inline-flex;padding:0.3rem 0.7rem;margin:0.3rem 0">{opp["fit_score"]}</div>',
                        unsafe_allow_html=True)
            if opp["eligible"] == 0:
                st.markdown(f":red[**Not eligible:** {opp['ineligible_reason']}]")
            if opp["hidden_reason"]:
                st.caption(f"Hidden from your lists: {opp['hidden_reason']}")
        dl = parse_deadline(opp["response_deadline"])
        if dl:
            days = days_until(dl, datetime.now(timezone.utc))
            count = ("Closed" if days < 0 else "Due today" if days == 0 else f"{days} day{'s' if days != 1 else ''} left")
            color = "gray" if days < 0 else "red" if days <= 3 else "orange" if days < 7 else "blue"
            st.markdown(f'<div class="cf-rail-label">Response deadline</div>', unsafe_allow_html=True)
            st.markdown(f":{color}[**{count}**]  \n{dl.astimezone().strftime('%a, %b %d, %Y at %I:%M %p').replace(' 0', ' ')}")
        else:
            st.markdown("**No deadline listed**")
        st.link_button("Open on SAM.gov", opp["sam_link"], icon=":material/open_in_new:", type="primary",
                       width="stretch")
        if opp["deadline_utc"]:
            from export import posting_ics
            st.download_button("Add to calendar", posting_ics(notice_id), file_name=f"deadline-{notice_id[:8]}.ics",
                               mime="text/calendar", icon=":material/calendar_add_on:", width="stretch",
                               help="Downloads a calendar file with the deadline and a reminder the day before.")
        st.caption("Free help with bids: your local [APEX Accelerator](https://www.apexaccelerators.us/).")

    # Actions: pipeline, notes, not for me
    if cid:
        entry = get_entry(cid, notice_id)
        with st.container(border=True):
            if not entry:
                st.button("Add to pipeline", icon=":material/bookmark_add:", type="secondary", width="stretch",
                          on_click=quick_save, args=(cid, notice_id))
            else:
                st.selectbox(
                    "Pipeline status", STATUSES, index=STATUSES.index(entry["status"]),
                    format_func=lambda s: f"{STATUS_ICONS[s]} {s}", key=f"status_{notice_id}",
                    on_change=lambda: (set_status(cid, notice_id, st.session_state[f"status_{notice_id}"]),
                                       st.toast(f"Moved to {st.session_state[f'status_{notice_id}']}")),
                )
                with st.form(f"notes_{notice_id}", border=False):
                    c1, c2 = st.columns(2)
                    due = c1.date_input("Your due date", value=date.fromisoformat(entry["due_date"])
                                        if entry["due_date"] else None, format="MM/DD/YYYY")
                    owner = c2.text_input("Owner", value=entry["owner"] or "", placeholder="Who's on it")
                    notes = st.text_area("Notes", value=entry["notes"] or "", height=90,
                                         placeholder="Teaming partners, questions for the CO, bid/no-bid thoughts...")
                    if st.form_submit_button("Save", width="stretch"):
                        set_notes(cid, notice_id, notes)
                        set_details(cid, notice_id, due.isoformat() if due else None, owner)
                        st.toast("Saved.", icon=":material/check:")
                outcome = outcomes.STATUS_TO_OUTCOME.get(entry["status"])
                if outcome:
                    result_form(outcome)
            if notice_id in not_for_me_ids(cid):
                st.button("Show this again", icon=":material/visibility:", type="tertiary",
                          on_click=quick_undo_hide, args=(cid, notice_id))
            else:
                st.button("Not for me", icon=":material/thumb_down:", type="tertiary",
                          help="Hide it from your lists and show fewer like it",
                          on_click=quick_not_for_me, args=(cid, notice_id))

    # Key facts
    contacts = [c for c in (raw.get("pointOfContact") or []) if c.get("fullName") or c.get("email")]
    primary = next((c for c in contacts if c.get("type") == "primary"), contacts[0] if contacts else None)
    amounts = dollar_amounts(text_for_facts)
    qty = QTY_PATTERN.findall(text_for_facts)
    facts = {
        "Agency": agency[0] if agency else None,
        "Set-aside": set_aside_name(opp["set_aside_code"]) or opp["set_aside"] or "None (open to all)",
        "Product/service": psc_label(opp["psc_code"]),
        "Industry (NAICS)": naics_label(opp["naics_code"]),
        "Place": where(opp),
        "Value": money(max(amounts)) + " (stated in the text)" if amounts else None,
        "Quantity": qty[0] if qty else None,
        "Posted": short_date(opp["posted_date"]),
        "Solicitation number": opp["solicitation_number"],
        "Contracting officer": (primary.get("fullName") or "") if primary else None,
    }
    ai_facts = {}
    ai = saved_summary(opp)
    if ai:
        for f in ai.get("key_facts", []):
            if "question" in f["label"].lower():
                ai_facts["Question deadline"] = f["value"]
    facts |= ai_facts
    brief = ai_briefs.latest(notice_id, "brief", cid)
    if brief:  # fill gaps with what the AI brief found (marked so you know where it came from)
        bf = brief.get("facts", {})
        for label, key in [("Quantity", "quantity"), ("Delivery", "delivery_date"), ("Value", "estimated_value"),
                           ("Question deadline", "question_deadline")]:
            if not facts.get(label) and bf.get(key):
                facts[label] = f"{bf[key]} (AI)"
        if not facts.get("Contracting officer") and bf.get("contact"):
            facts["Contracting officer"] = f"{bf['contact']} (AI)"
    import awards  # competition signal, only if award history was already looked up (never calls the API here)
    past = awards.cached(opp)
    if past:
        facts["Past awards"] = f"{awards.SIGNALS[past['signal']][0]} ({past['winner_count']}{'+' if past['more'] else ''} winners)"
    rows = "".join(f'<div class="cf-fact"><div class="k">{html.escape(k)}</div><div class="v">{html.escape(str(v))}</div></div>'
                   for k, v in facts.items() if v)
    st.markdown(f'<div class="cf-facts" style="grid-template-columns:1fr">{rows}</div>', unsafe_allow_html=True)
    if primary and primary.get("email"):
        st.markdown(f":material/mail: [{primary['email']}](mailto:{primary['email']})")

# ============================ Main column =====================================
VERDICT_COLORS = {"Worth a close look": "green", "Maybe": "orange", "Probably skip": "gray"}
BID_COLORS = {"Bid": "green", "Maybe": "orange", "No bid": "gray"}
RATING_ICONS = {"Good": ":green[:material/check_circle:]", "Neutral": ":gray[:material/remove:]",
                "Concern": ":orange[:material/warning:]"}
checklist = ai_briefs.latest(notice_id, "checklist")


def run_brief() -> None:
    try:
        with st.spinner("Claude is reading the saved posting..."):
            stats = ai_briefs.run(notice_ids=[notice_id])
        if stats.errors:
            st.error(stats.errors[0])
        elif stats.stopped_by_cap:
            st.warning("Today's AI spend cap is reached (AI_SPEND_CAP_USD). Try again tomorrow or raise the cap.")
        elif stats.refused or stats.cut_off:
            st.warning("Claude couldn't write a brief for this posting. Nothing was saved.")
        else:
            st.toast("Brief ready.", icon=":material/auto_awesome:")
            st.rerun()
    except SummaryError as e:
        st.error(str(e))


def ai_source(model: str | None, files_used: int | None = 0) -> str:
    files = (f" and its {files_used} attachment{'s' if files_used != 1 else ''}" if files_used
             else ", not its attachments")
    return (f"AI-written from [the posting on SAM.gov]({opp['sam_link']}){files}"
            + (f" by {model}" if model else "") + ". Check the details before you bid.")


def run_files() -> None:
    try:
        with st.spinner("Downloading and reading the attachments..."):
            c = attachments.fetch(opp)
        st.toast(f"Read {c['read']} file(s)." + (f" {c['scanned']} scanned (no text)." if c["scanned"] else ""),
                 icon=":material/description:")
        st.rerun()
    except attachments.AttachmentError as e:
        st.error(str(e))


def safe_label(text: str) -> str:
    """File names go into expander labels, which read markdown; strip the characters that would format."""
    return re.sub(r"[\[\]*_`#<>|~]", " ", text or "").strip() or "Attachment"


SUGGESTED_QUESTIONS = ["What certifications or registrations are required?", "How and where do I submit?",
                       "Is there a site visit or a deadline for questions?"]


def md_safe(text: str) -> str:
    """Streamlit markdown reads $...$ as math; escape dollar signs in AI text (it's full of prices)."""
    return (text or "").replace("$", "\\$")


def local_time(stamp: str) -> str:
    """Database times are UTC; show them in the computer's own time zone, like "Dec 18, 11:44 AM"."""
    try:
        dt = datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).astimezone()
    except (TypeError, ValueError):
        return stamp or ""
    return dt.strftime("%b %d, %I:%M %p").replace(" 0", " ")


def run_question(question: str) -> None:
    try:
        with st.spinner("Claude is reading the posting and its attachments..."):
            qa.ask(opp, question)
        st.session_state["detail_open_tab"] = "ask"   # its label gains a count, so keep it open
        st.rerun()
    except qa.QuestionError as e:
        st.warning(str(e))
    except SummaryError as e:
        st.error(str(e))


files_read = attachments.saved(notice_id)
n_files_read = sum(1 for f in files_read if f["status"] == "read" and f["text"])


def run_summary() -> None:
    try:
        wait = "" if opp["description"] else " Fetching the full text from SAM.gov first, about a minute."
        with st.spinner("Claude is reading the posting..." + wait):
            summarize(notice_id)
        st.toast("Summary ready.", icon=":material/auto_awesome:")
        st.rerun()
    except (SummaryError, SamError) as e:
        st.error(str(e))


def run_matrix() -> None:
    try:
        with st.spinner("Claude is reading the posting and every attachment... (up to a minute for long ones)"):
            m = compliance.build(opp)
        st.toast(f"Matrix ready: {len(m['items'])} items.", icon=":material/fact_check:")
        st.session_state["detail_open_tab"] = "matrix"   # its label gains a count, so keep it open
        st.rerun()
    except compliance.ComplianceError as e:
        st.warning(str(e))
    except SummaryError as e:
        st.error(str(e))


def save_matrix_edits(items: list, edited, saved: dict) -> None:
    """Write back only the rows whose status, owner or notes changed in the table."""
    for it, (_, row) in zip(items, edited.iterrows()):
        old = saved.get(it["key"], {"status": compliance.STATUSES[0], "owner": "", "notes": ""})
        new = {"status": row["Status"] or compliance.STATUSES[0], "owner": row["Owner"] or "",
               "notes": row["Notes"] or ""}
        if new != old:
            compliance.set_status(cid, notice_id, it["key"], **new)
            saved[it["key"]] = new


files = raw.get("resourceLinks") or []
matrix = compliance.latest(notice_id)
with main:
    n_items = len(checklist["items"]) if checklist else 0
    asked = qa.history(notice_id)
    labels = ["Overview", f"Checklist ({n_items})" if checklist else "Checklist",
              f"Compliance ({len(matrix['items'])})" if matrix else "Compliance",
              f"Ask ({len(asked)})" if asked else "Ask", "Description",
              f"Attachments ({len(files)})", f"History ({len(changes)})", "Competition"]
    reopen = {"matrix": labels[2], "ask": labels[3]}.get(st.session_state.pop("detail_open_tab", None))
    t_over, t_check, t_matrix, t_ask, t_desc, t_files, t_hist, t_awards = st.tabs(labels, default=reopen)

    with t_over:
        # Quick AI brief: bid / no-bid, labeled as AI-written.
        with st.container(border=True, key="ai_brief"):
            st.markdown('<span class="cf-ai-label">:material/auto_awesome: Bid / no-bid · AI-written</span>',
                        unsafe_allow_html=True)
            if brief:
                bid = brief["bid"]
                st.markdown(f":{BID_COLORS.get(bid['recommendation'], 'gray')}-badge[**{bid['recommendation']}**] "
                            f"&nbsp; {bid['confidence']} confidence")
                st.markdown("  \n".join(brief["summary_lines"]))
                st.markdown("  \n".join(f"{RATING_ICONS.get(r['rating'], '')} **{ai_briefs.FACTOR_NAMES[r['factor']]}:** "
                                         f"{r['note']}" for r in bid["reasons"]))
                st.caption(ai_source(brief.get("_model"), brief.get("files_used")))
            else:
                st.caption("A quick read of the saved posting: a short summary, key facts, and a bid / no-bid call "
                           "with reasons (fit, requirements, competition, cost, risk, time). Costs well under a cent.")
                if st.button("Get a bid / no-bid", icon=":material/auto_awesome:", key="brief_btn"):
                    run_brief()

        # Detailed AI summary, labeled as AI-written.
        with st.container(border=True):
            st.markdown('<span class="cf-ai-label">:material/auto_awesome: Detailed summary · written by Claude</span>',
                        unsafe_allow_html=True)
            if ai:
                color = VERDICT_COLORS.get(ai.get("verdict"), "gray")
                st.markdown(f":{color}-badge[**{ai.get('verdict', '')}**]")
                st.markdown(ai.get("summary", ""))
                if ai.get("fit_for_company"):
                    st.markdown(f"**Fit:** {ai['fit_for_company']}")
                if ai.get("watch_outs"):
                    st.markdown("**Watch out for:**  \n" + "  \n".join(f":orange[:material/warning:] {w}"
                                                                      for w in ai["watch_outs"]))
                if ai.get("key_facts"):
                    with st.expander("Key facts Claude found"):
                        st.markdown("  \n".join(f"**{f['label']}:** {f['value']}" for f in ai["key_facts"]))
                st.caption(f"AI-written from [the posting on SAM.gov]({opp['sam_link']}), not its attachments"
                           + (f" (model: {ai['model']})" if ai.get("model") else "")
                           + ". Check the details before you bid.")
                if st.button("Rewrite summary", type="tertiary", icon=":material/refresh:",
                             help="Uses the Claude API again, for example after you change your profile"):
                    run_summary()
            else:
                st.caption("Claude reads the posting and gives you a plain-English summary, the key facts, risks "
                           "and a verdict. Each summary costs a fraction of a cent to a few cents.")
                if st.button("Summarize with Claude", icon=":material/auto_awesome:", type="primary"):
                    run_summary()

        # Why it fits
        if opp["fit_score"] is not None and opp["breakdown"]:
            bd = json.loads(opp["breakdown"])
            st.markdown("##### Why this score")
            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**What raised it**  \n" + ("  \n".join(f":green[:material/add_circle:] {u}" for u in bd["ups"])
                                                        or "_Nothing yet._"))
            with c2:
                st.markdown("**What lowered it**  \n" + ("  \n".join(f":orange[:material/remove_circle:] {d}" for d in bd["downs"])
                                                         or "_Nothing._"))
            for cap in bd.get("caps", []):
                st.caption(f":material/vertical_align_top: {cap}")
            for note in bd.get("notes", []):
                st.info(note, icon=":material/lightbulb:")
            st.page_link("views/how_scoring.py", label="How the score works", icon=":material/calculate:")
        elif opp["fit_score"] is not None:
            st.markdown("##### Why this score")
            st.markdown(reason_lines(opp["reasons"]))
        elif not profile:
            st.caption("Set up your company profile to see how well this fits.")

        if contacts:
            st.markdown("##### Contacts")
            for c in contacts:
                bits = [f"**{c.get('fullName') or 'Contact'}**"]
                if c.get("title"):
                    bits.append(c["title"])
                if c.get("email"):
                    bits.append(f"[{c['email']}](mailto:{c['email']})")
                if c.get("phone"):
                    bits.append(c["phone"])
                st.markdown(f"{'⭐ ' if c.get('type') == 'primary' else ''}" + "  ·  ".join(bits))

    with t_check:
        if checklist and checklist["items"]:
            done = ai_briefs.ticks(cid, notice_id) if cid else set()
            st.caption(f"{len(done & {i['key'] for i in checklist['items']})} of {len(checklist['items'])} done. "
                       "Tick items off as you prepare your bid; your ticks are saved.")
            for cat in ai_briefs.CHECK_CATEGORIES:
                items = [i for i in checklist["items"] if i["category"] == cat]
                if not items:
                    continue
                st.markdown(f"**{ai_briefs.CATEGORY_NAMES[cat]}**")
                for it in items:
                    label = it["item"] + (f" — {it['due']}" if it["due"] else "")
                    key = f"tick_{it['key']}"
                    st.checkbox(label, value=it["key"] in done, key=key, disabled=not cid,
                                on_change=lambda k=it["key"], w=key: ai_briefs.set_tick(cid, notice_id, k,
                                                                                         st.session_state[w]))
            st.caption(ai_source(checklist.get("_model"), checklist.get("files_used")))
        elif checklist:
            st.markdown('<div class="cf-empty">Claude found no specific requirements in the description.</div>',
                        unsafe_allow_html=True)
        elif (description and description != NO_DESCRIPTION) or n_files_read:
            st.markdown('<div class="cf-empty">No requirements checklist yet. Claude can list every certification, '
                        'form, page limit and deadline from the description.</div>', unsafe_allow_html=True)
            if st.button("Make the checklist", icon=":material/checklist:", key="check_btn"):
                run_brief()
        else:
            st.markdown('<div class="cf-empty">The checklist is made from the full description and attachments. '
                        'Fetch the description or read the attachments first.</div>', unsafe_allow_html=True)

    with t_matrix:
        has_text = (description and description != NO_DESCRIPTION) or n_files_read
        if not matrix:
            st.markdown('<div class="cf-empty">A <b>compliance matrix</b> lists every requirement your proposal must '
                        'meet: what to include and how (volumes, page limits, format), how offers are judged, every '
                        '"shall" in the work, required forms, and every deadline. Each item keeps the exact words it '
                        'came from, checked against the document. Track each one to done and export it to Excel. '
                        'Usually one to a few cents.</div>', unsafe_allow_html=True)
            if not has_text:
                st.caption("Fetch the description or read the attachments first: there's nothing to read yet.")
            else:
                if files and not n_files_read:
                    st.caption(":material/lightbulb: Read the attachments first (Attachments tab): the instructions "
                               "and evaluation criteria are almost always in them.")
                if st.button("Build the compliance matrix", icon=":material/fact_check:", type="primary",
                             key="matrix_btn"):
                    run_matrix()
        else:
            import pandas as pd
            items = matrix["items"]
            saved_status = compliance.statuses(cid, notice_id) if cid else {}
            st.markdown('<span class="cf-ai-label">:material/auto_awesome: Compliance matrix · AI-written</span>',
                        unsafe_allow_html=True)
            progress_slot = st.empty()   # filled in below the table, after any edits are saved
            if matrix.get("evaluation_basis"):
                st.markdown(f"**How the award is decided:** {md_safe(matrix['evaluation_basis'])}")
            if matrix.get("submission"):
                st.markdown(f"**How to submit:** {md_safe(matrix['submission'])}")
            unchecked = sum(1 for i in items if not i["verified"])
            if unchecked:
                st.caption(f":orange[:material/help:] {unchecked} item{' quotes' if unchecked == 1 else 's quote'} "
                           "text we couldn't find word for word in the documents (marked ⚠). Check "
                           f"{'it' if unchecked == 1 else 'those'} against the solicitation.")
            cov = matrix.get("coverage") or {}
            if cov.get("skipped_parts"):
                st.warning(f"This solicitation is very long: the matrix covers the first "
                           f"{cov['read_chars'] * 100 // max(cov['total_chars'], 1)}% of the text. Check the rest "
                           "yourself.", icon=":material/warning:")
            if not compliance.is_current(notice_id, matrix):
                st.info("More attachments were read since this matrix was built.", icon=":material/update:")
                if st.button("Rebuild with the new attachments", icon=":material/auto_awesome:", key="matrix_rebuild"):
                    run_matrix()

            kinds = [k for k in compliance.KINDS if any(i["kind"] == k for i in items)]
            show = st.pills("Show", ["All"] + [compliance.KIND_NAMES[k] for k in kinds], default="All",
                            key="matrix_kind", label_visibility="collapsed")
            pick = [k for k in kinds if compliance.KIND_NAMES[k] == show]
            visible = [i for i in items if not pick or i["kind"] in pick]
            df = pd.DataFrame([{
                "Type": compliance.SHORT_NAMES[i["kind"]],
                "Section": i["ref"], "Requirement": i["requirement"],
                "Text": ("" if i["verified"] else "⚠ ") + i["quote"],
                "Source": i["source"], "Volume": i["volume"], "Page limit": i["page_limit"], "Due": i["due"],
                "Status": saved_status.get(i["key"], {}).get("status", compliance.STATUSES[0]),
                "Owner": saved_status.get(i["key"], {}).get("owner", ""),
                "Notes": saved_status.get(i["key"], {}).get("notes", ""),
            } for i in visible])
            edited = st.data_editor(
                df, hide_index=True, width="stretch", key=f"matrix_{show}",
                column_order=["Status", "Requirement", "Section", "Type", "Due", "Page limit", "Owner", "Notes",
                              "Text", "Source", "Volume"],
                disabled=["Type", "Section", "Requirement", "Text", "Source", "Volume", "Page limit", "Due"]
                if cid else True,
                column_config={
                    "Requirement": st.column_config.TextColumn(width="large", help="Double-click a cell to read it all"),
                    "Type": st.column_config.TextColumn(width="small"),
                    "Section": st.column_config.TextColumn(width="small"),
                    "Text": st.column_config.TextColumn("Exact text", width="medium",
                                                        help="Copied from the document. ⚠ = not found word for word"),
                    "Status": st.column_config.SelectboxColumn(options=compliance.STATUSES, required=True),
                    "Owner": st.column_config.TextColumn(help="Who's writing this part"),
                    "Notes": st.column_config.TextColumn(width="medium"),
                })
            if cid:
                save_matrix_edits(visible, edited, saved_status)
            else:
                st.caption("Set up your company profile to track status, owners and notes.")
            prog = compliance.progress(items, saved_status)
            progress_slot.progress(prog["share"], text=f"{prog['done']} of {prog['total']} done"
                                   + (f" · {prog['drafting']} drafting" if prog["drafting"] else ""))

            with st.expander("Read each item in full", icon=":material/format_quote:"):
                for n, it in enumerate(visible, 1):
                    mark = ":green[:material/verified:]" if it["verified"] else ":orange[:material/help:]"
                    where = " · ".join(x for x in (it["ref"], safe_label(it["source"])) if x)
                    st.markdown(f"**{n}. {md_safe(it['requirement'])}**  \n{mark} *\u201c{md_safe(it['quote'])}\u201d*"
                                f"  \n:gray[{compliance.SHORT_NAMES[it['kind']]} · {md_safe(where)}"
                                + (f" · due {md_safe(it['due'])}" if it["due"] else "")
                                + (f" · {md_safe(it['page_limit'])}" if it["page_limit"] else "") + "]")

            vols = compliance.outline(items)
            if vols:
                with st.expander(f"Proposal outline ({len(vols)} part{'s' if len(vols) != 1 else ''})",
                                 icon=":material/list_alt:"):
                    for v in vols:
                        st.markdown(f"**{md_safe(v['volume'])}**" + (f" · {md_safe(v['page_limit'])}" if v["page_limit"] else ""))
                        lines = [f"- {md_safe(((it['ref'] + ' ') if it['ref'] else '') + it['requirement'])}"
                                 for it in v["instructions"]]
                        lines += [f"- *Judged on:* {md_safe(it['requirement'])}" for it in v["evaluation"]]
                        st.markdown("\n".join(lines))
            c1, c2, c3 = st.columns([1, 1, 1.4], vertical_alignment="center")
            c1.download_button("Excel", compliance.workbook(opp, matrix, saved_status),
                               file_name=f"compliance-{(opp['solicitation_number'] or notice_id[:8])}.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               icon=":material/download:", width="stretch",
                               help="The matrix, a proposal outline and where it came from, with your status and notes")
            c2.download_button("CSV", compliance.csv_text(matrix, saved_status),
                               file_name=f"compliance-{notice_id[:8]}.csv", mime="text/csv",
                               icon=":material/download:", width="stretch")
            if c3.button("Rebuild", type="tertiary", icon=":material/refresh:", key="matrix_redo",
                         help="Read everything again (uses the Claude API). Your status and notes are kept."):
                run_matrix()   # replaces the saved matrix only once the new one is complete
            n_src = len(matrix.get("sources") or [])
            st.caption(f"AI-written by {matrix.get('_model')} from [the posting on SAM.gov]({opp['sam_link']}) and "
                       f"{n_src} document{'s' if n_src != 1 else ''} (description and attachments) · built "
                       f"{local_time(matrix.get('_at'))}. Check every item against the solicitation before you submit.")

    with t_ask:
        has_text = (description and description != NO_DESCRIPTION) or n_files_read
        st.caption("Ask anything about this posting. Claude answers only from the description and the attachments "
                   "you've read, and quotes where it found the answer. About half a cent a question.")
        if not has_text:
            st.markdown('<div class="cf-empty">There\'s nothing to read yet. Fetch the description or read the '
                        'attachments first.</div>', unsafe_allow_html=True)
        else:
            if files and not n_files_read:
                st.caption(":material/lightbulb: Read the attachments first (Attachments tab): that's where most "
                           "requirements are.")
            with st.form("ask_form", clear_on_submit=True, border=False):
                question = st.text_input("Your question", max_chars=qa.MAX_QUESTION_CHARS,
                                         placeholder="Do they need a security clearance? Can I subcontract?")
                if st.form_submit_button("Ask", icon=":material/auto_awesome:", type="primary"):
                    run_question(question)
            if not asked:
                st.caption("Or try one of these:")
                for i, sq in enumerate(SUGGESTED_QUESTIONS):
                    if st.button(sq, key=f"ask_suggest_{i}", type="tertiary", icon=":material/chat:"):
                        run_question(sq)
        for item in asked:
            with st.container(border=True):
                st.markdown(f"**{md_safe(item['question'])}**")
                st.markdown(md_safe(item["answer"]))
                for q in item.get("quotes", []):
                    if q["verified"]:
                        st.markdown(f":green[:material/verified:] *\u201c{md_safe(q['quote'])}\u201d*  \n"
                                    f":gray[Found in {md_safe(safe_label(q['source']))}]")
                    else:
                        st.markdown(f":orange[:material/help:] *\u201c{md_safe(q['quote'])}\u201d*  \n"
                                    f":orange[Couldn't find this exact text in {md_safe(safe_label(q['source']))}; "
                                    "check it before relying on it.]")
                n_src = len(item.get("sources", []))
                c1, c2 = st.columns([5, 1], vertical_alignment="center")
                c1.caption(f"AI-written by {item['model']} from {n_src} source{'s' if n_src != 1 else ''} "
                           f"(description and attachments) · {local_time(item['at'])}")
                if c2.button("Delete", key=f"qa_del_{item['id']}", type="tertiary", icon=":material/delete:"):
                    qa.forget(item["id"])
                    st.rerun()

    with t_desc:
        if description:
            if description == NO_DESCRIPTION:
                st.caption(description)
            else:
                with st.container(border=True, height=520):
                    st.text(clean_description(description))
        else:
            st.markdown('<div class="cf-empty">The full text hasn\'t been downloaded yet. Fetching it uses 1 of your '
                        'daily SAM.gov API calls, and SAM.gov can take about a minute to answer.</div>',
                        unsafe_allow_html=True)
            if st.button("Fetch full description", icon=":material/download:"):
                try:
                    with st.spinner("Asking SAM.gov... this can take about a minute."):
                        fetch_description(notice_id)
                        score_all()  # keywords in the new text can change the fit score
                    st.toast("Description saved.")
                    st.rerun()
                except SamError as e:
                    st.error(str(e))

    with t_files:
        if files:
            by_url = {f["url"]: f for f in files_read}
            unread = [u for u in files[:attachments.MAX_FILES_PER_POSTING] if u not in by_url]
            if unread:
                st.markdown(f'<div class="cf-empty">{len(unread)} attachment{"s" if len(unread) != 1 else ""} not read '
                            'yet. Reading them lets the checklist and bid / no-bid use what\'s inside (statement of '
                            'work, specs, forms). This doesn\'t use your SAM.gov API calls.</div>',
                            unsafe_allow_html=True)
                if st.button("Read attachments", icon=":material/description:", key="files_btn"):
                    run_files()
            stale = [r for r in (brief, checklist) if r and (r.get("files_used") or 0) < n_files_read]
            if n_files_read and stale:
                st.info("The bid / no-bid and checklist were written before these attachments were read.",
                        icon=":material/update:")
                if st.button("Update the AI with the attachments", icon=":material/auto_awesome:", key="files_ai_btn"):
                    run_brief()
            for i, url in enumerate(files, 1):
                f = by_url.get(url)
                if not f:
                    st.markdown(f":material/attach_file: [Attachment {i}]({url})")
                    continue
                icon = ":material/check_circle:" if f["status"] == "read" else ":material/info:"
                bits = [safe_label(f["file_name"])]
                if f["pages"]:
                    bits.append(f"{f['pages']} page{'s' if f['pages'] != 1 else ''}")
                if f["status"] != "read":
                    bits.append(attachments.STATUS_TEXT.get(f["status"], f["status"]))
                with st.expander(" · ".join(bits), icon=icon):
                    st.markdown(f":material/download: [Download from SAM.gov]({url})")
                    if f["text"]:
                        preview = f["text"][:5000]
                        with st.container(height=320):
                            st.text(preview + ("\n\n[... preview cut here; the AI reads more ...]"
                                               if len(f["text"]) > 5000 else ""))
                    elif f["status"] == "failed" and f["error"]:
                        st.caption(f["error"])
        else:
            st.markdown('<div class="cf-empty">No attachments listed on SAM.gov for this posting.</div>',
                        unsafe_allow_html=True)

    with t_hist:
        if changes:
            for c in changes:
                st.markdown(f"**{amendments.ago(c['changed_at']) or c['changed_at'][:10]}:** {c['text']}")
        else:
            st.markdown('<div class="cf-empty">No changes recorded. If the agency amends this posting, '
                        'you\'ll see what changed here.</div>', unsafe_allow_html=True)
        if len(versions) > 1:
            st.caption("All versions of this posting (SAM.gov gives each amendment its own notice):")
            for v in versions:
                mark = " (this one)" if v["notice_id"] == notice_id else ""
                st.page_link("views/detail.py", query_params={"id": v["notice_id"]},
                             label=f"{(v['posted_date'] or '')[:10]} · {v['notice_type'] or 'Notice'}{mark}")
        if cid:
            steps = history(cid, notice_id)
            if steps:
                st.caption("Your pipeline: " + " → ".join(f"{s['status']} ({s['at'][:10]})" for s in steps))

    with t_awards:
        from awards_ui import render_award_history
        from competitors_ui import render_competition
        render_competition(opp)
        st.divider()
        st.markdown("##### Across the whole agency")
        render_award_history(opp)
