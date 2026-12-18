import json

import streamlit as st

import history as amendments  # "history" is taken by pipeline.history below
from ai import SummaryError, saved_summary, summarize
from codes import naics_label, notice_help, notice_label, psc_label
from company import load_profile
from db import get_conn
from pipeline import STATUS_ICONS, STATUSES, get_entry, history, set_notes, set_status
from sam_pull import NO_DESCRIPTION, SamError, fetch_description
from scoring import score_all
from ui import page_header, agency_parts, clean_description, deadline_text, reason_lines, score_badge, short_date, where

notice_id = st.query_params.get("id")
if not notice_id:
    st.info("Pick a posting from Today's Matches, All New Postings or Search to see its details.")
    st.stop()

profile = load_profile()
with get_conn() as conn:
    opp = conn.execute(
        """SELECT o.*, m.fit_score, m.reasons FROM opportunities o
           LEFT JOIN matches m ON m.opportunity_id = o.notice_id AND m.company_id = ?
           WHERE o.notice_id = ?""",
        (profile["id"] if profile else -1, notice_id),
    ).fetchone()

if not opp:
    st.error("That posting isn't in the database.")
    st.stop()

raw = json.loads(opp["raw_json"] or "{}")

# ---- Header --------------------------------------------------------------
agency = []
for part in agency_parts(opp):  # drop offices that just repeat the level above
    if not agency or part.split()[0].lower() != agency[-1].split()[0].lower():
        agency.append(part)
page_header(opp["title"], " › ".join(agency) or "Unknown agency",
            eyebrow=f"{opp['notice_type'] or 'Posting'} · {where(opp)} · {deadline_text(opp['response_deadline'])}")
st.link_button("Open on SAM.gov", opp["sam_link"], icon=":material/open_in_new:", type="primary")

# ---- Amendments ------------------------------------------------------------
with get_conn() as conn:
    changes = amendments.for_posting(conn, notice_id, opp["solicitation_key"])
    versions = amendments.versions(conn, opp["solicitation_key"])
newest = next((v for v in versions if v["is_latest"]), None)
if newest and newest["notice_id"] != notice_id:
    st.warning("This is an older version of the posting. A newer version was posted.", icon=":material/history:")
    st.page_link("views/detail.py", label="Open the newest version", icon=":material/arrow_forward:",
                 query_params={"id": newest["notice_id"]})
elif changes:
    st.info(f"**Updated {amendments.ago(changes[0]['changed_at'])}:** {amendments.headline(changes)}",
            icon=":material/update:")

# ---- Pipeline ------------------------------------------------------------
if profile:
    cid = profile["id"]
    entry = get_entry(cid, notice_id)
    with st.container(border=True):
        if not entry:
            c1, c2 = st.columns([3, 2])
            c1.markdown("**Pipeline:** not tracking this posting yet.")
            c2.button("Save to pipeline", icon=":material/bookmark_add:", type="primary", width="stretch",
                      on_click=set_status, args=(cid, notice_id, "Interested"))
        else:
            c1, c2 = st.columns([1, 2])
            with c1:
                st.selectbox(
                    "Pipeline status", STATUSES, index=STATUSES.index(entry["status"]),
                    format_func=lambda s: f"{STATUS_ICONS[s]} {s}", key=f"status_{notice_id}",
                    on_change=lambda: set_status(cid, notice_id, st.session_state[f"status_{notice_id}"]),
                )
                steps = history(cid, notice_id)
                if steps:
                    st.caption("History: " + " → ".join(f"{s['status']} ({s['at'][:10]})" for s in steps))
            with c2:
                with st.form(f"notes_{notice_id}", border=False):
                    notes = st.text_area("Notes", value=entry["notes"] or "", height=100,
                                         placeholder="Teaming partners, questions for the CO, bid/no-bid thoughts...")
                    if st.form_submit_button("Save notes"):
                        set_notes(cid, notice_id, notes)
                        st.toast("Notes saved")

# ---- Fit -----------------------------------------------------------------
if profile and opp["fit_score"] is not None:
    with st.container(border=True):
        st.markdown(f"#### {score_badge(opp['fit_score'])} Fit for {profile['name']}")
        st.markdown(reason_lines(opp["reasons"]))

# ---- AI summary ----------------------------------------------------------
VERDICT_COLORS = {"Worth a close look": "green", "Maybe": "orange", "Probably skip": "gray"}


def run_summary() -> None:
    try:
        wait = "" if opp["description"] else " Fetching the full text from SAM.gov first, about a minute."
        with st.spinner("Claude is reading the posting..." + wait):
            summarize(notice_id)
        st.rerun()
    except (SummaryError, SamError) as e:
        st.error(str(e))


st.subheader(":material/auto_awesome: AI summary")
ai = saved_summary(opp)
if ai:
    with st.container(border=True):
        color = VERDICT_COLORS.get(ai.get("verdict"), "gray")
        st.markdown(f":{color}-badge[**{ai.get('verdict', '')}**]")
        st.markdown(ai.get("summary", ""))
        if ai.get("fit_for_company"):
            st.markdown(f"**Fit:** {ai['fit_for_company']}")
        if ai.get("watch_outs"):
            st.markdown("**Watch out for:**  \n" + "  \n".join(f":orange[:material/warning:] {w}" for w in ai["watch_outs"]))
        if ai.get("key_facts"):
            st.markdown("**Key facts from the full text:**  \n"
                        + "  \n".join(f"**{f['label']}:** {f['value']}" for f in ai["key_facts"]))
        st.caption("Written by Claude from the posting text, not its attachments. Check the details on SAM.gov "
                   "before you bid.")
    if st.button("Rewrite summary", help="Uses the Claude API again, for example after you change your profile"):
        run_summary()
else:
    st.caption("Claude reads the full posting and gives you a plain-English summary, the key facts, "
               "risks to watch for and a verdict. Each summary costs a few cents of Claude API usage.")
    if st.button("Summarize with Claude", icon=":material/auto_awesome:", type="primary"):
        run_summary()

# ---- Key facts -----------------------------------------------------------
st.subheader("Key facts")
facts = {
    "Notice type": f"{notice_label(opp['notice_type'])} ({opp['notice_type']})" if opp["notice_type"] else None,
    "Solicitation number": opp["solicitation_number"],
    "Response deadline": deadline_text(opp["response_deadline"]),
    "Posted": short_date(opp["posted_date"]) or opp["posted_date"],
    "NAICS": naics_label(opp["naics_code"]),
    "Product/service code": psc_label(raw.get("classificationCode")),
    "Set-aside": opp["set_aside"] or "None listed",
    "Place of performance": where(opp),
    "Active": opp["active"],
}
left, right = st.columns(2)
items = [(k, v) for k, v in facts.items() if v]
half = (len(items) + 1) // 2
for col, chunk in ((left, items[:half]), (right, items[half:])):
    col.markdown("  \n".join(f"**{k}:** {v}" for k, v in chunk))

# ---- Contacts ------------------------------------------------------------
contacts = [c for c in (raw.get("pointOfContact") or []) if c.get("fullName") or c.get("email")]
if contacts:
    st.subheader("Contacts")
    for c in contacts:
        bits = [f"**{c.get('fullName') or 'Contact'}**"]
        if c.get("title"):
            bits.append(c["title"])
        if c.get("email"):
            bits.append(f"[{c['email']}](mailto:{c['email']})")
        if c.get("phone"):
            bits.append(c["phone"])
        st.markdown(f"{'⭐ ' if c.get('type') == 'primary' else ''}" + "  ·  ".join(bits))

# ---- Attachments ---------------------------------------------------------
files = raw.get("resourceLinks") or []
if files:
    st.subheader(f"Attachments ({len(files)})")
    st.caption("Downloads come straight from SAM.gov. File names show once downloaded.")
    st.markdown("  \n".join(f"[Attachment {i}]({url})" for i, url in enumerate(files, 1)))

# ---- History ---------------------------------------------------------------
if changes or len(versions) > 1:
    st.subheader("History")
    for c in changes:
        st.markdown(f"**{amendments.ago(c['changed_at']) or c['changed_at'][:10]}:** {c['text']}")
    if len(versions) > 1:
        st.caption("All versions of this posting (SAM.gov gives each amendment its own notice):")
        for v in versions:
            mark = " (this one)" if v["notice_id"] == notice_id else ""
            st.page_link("views/detail.py", query_params={"id": v["notice_id"]},
                         label=f"{(v['posted_date'] or '')[:10]} · {v['notice_type'] or 'Notice'}{mark}")

# ---- Description ---------------------------------------------------------
st.subheader("Description")
description = opp["description"]
if description:
    if description == NO_DESCRIPTION:
        st.caption(description)
    else:
        with st.container(border=True, height=400):
            st.text(clean_description(description))
else:
    st.caption("The full text hasn't been downloaded yet. Fetching it uses 1 of your daily SAM.gov API calls, "
               "and SAM.gov can take about a minute to answer.")
    if st.button("Fetch full description"):
        try:
            with st.spinner("Asking SAM.gov... this can take about a minute."):
                fetch_description(notice_id)
                score_all()  # keywords in the new text can change the fit score
            st.rerun()
        except SamError as e:
            st.error(str(e))
