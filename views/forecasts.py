"""Agency Forecasts: planned purchases you import from a spreadsheet, ranked by fit.

There's no reliable government data feed for forecasts, so the owner downloads a spreadsheet (GSA's
forecast tool or any agency's forecast page) and uploads it here. See forecasts.py for how it's read.
"""

import logging

import pandas as pd
import streamlit as st

import forecasts
from company import load_profile
from ui import DETAIL_PAGE, empty_state, page_header, section, tiles

log = logging.getLogger("contract_finder")

GSA_FORECAST_URL = "https://acquisitiongateway.gov/forecast"

page_header("Agency Forecasts",
            "What agencies plan to buy in the coming months, before it's posted. Upload a forecast "
            "spreadsheet and see the planned buys that fit you best.", eyebrow="Business development")

profile = load_profile()
if not profile:
    empty_state("Set up your company profile first.", "views/profile.py", "Set up your company profile",
                ":material/apartment:")
    st.stop()

# ---- Import -----------------------------------------------------------------------------
have = forecasts.files()
with st.expander(":material/upload_file: Import a forecast spreadsheet", expanded=not have):
    st.markdown(
        f"1. Open the [GSA forecast tool]({GSA_FORECAST_URL}) (it covers many agencies) or an agency's own "
        "forecast page.\n"
        "2. Filter to your industry codes if you like, then use its **Export** or **Download** button "
        "(CSV or Excel).\n"
        "3. Upload the file here. Re-upload a newer copy any time: rows you already have are updated, not doubled.")
    up = st.file_uploader("Forecast file (.csv or .xlsx)", type=["csv", "xlsx", "txt"], key="fc_file")
    if up is not None:
        try:
            rows = forecasts.read_rows(up.getvalue(), up.name)
        except forecasts.ForecastError as e:
            st.error(str(e))
            rows = []
        except Exception:
            log.exception("Forecast file read failed: %s", up.name)
            st.error("Something went wrong reading that file. Try saving it as .csv and upload again.")
            rows = []
        if rows:
            h = forecasts.header_row(rows)
            headers = [c or f"Column {i + 1}" for i, c in enumerate(rows[h])]
            guess = forecasts.guess_mapping(headers)
            st.caption(f"Found {len(rows) - h - 1:,} rows. Check which column holds each detail "
                       "(the guesses are usually right).")
            options = [None] + list(range(len(headers)))
            mapping = {}
            cols = st.columns(3)
            for i, (field, label) in enumerate(forecasts.LABELS.items()):
                mapping[field] = cols[i % 3].selectbox(
                    label, options, index=options.index(guess.get(field)), key=f"fc_map_{field}",
                    format_func=lambda c: "(none)" if c is None else headers[c])
            recs = forecasts.records(rows, h, mapping)
            if not recs:
                st.warning("No rows with a title. Pick the column that holds the title or description.")
            else:
                st.dataframe(pd.DataFrame([{k: r[k] for k in ("title", "agency", "naics", "value", "award_date",
                                                              "set_aside")} for r in recs[:5]]),
                             hide_index=True, width="stretch")
                if st.button(f"Import {len(recs):,} forecasts", type="primary", icon=":material/download_done:"):
                    n = forecasts.save(recs, up.name)
                    st.toast(f"Imported: {n['new']} new, {n['updated']} updated.", icon=":material/check:")
                    st.rerun()

if not have:
    st.stop()

# ---- Results ----------------------------------------------------------------------------
items = forecasts.scored()
good = [f for f in items if f.get("eligible", True) and f.get("score", 0) >= 50]
posted = [f for f in items if f.get("posted")]
tiles([("Forecasts", f"{len(items):,}", "Planned purchases imported."),
       ("Good fit (50+)", f"{len(good):,}", "Scored 50 or more for your profile, and you can bid."),
       ("Now posted", f"{len(posted):,}", "A matching posting has appeared on SAM.gov.")], accent_first=True)

c1, c2, c3 = st.columns([2, 1, 1], vertical_alignment="bottom")
q = c1.text_input("Filter", placeholder="Word in the title or agency", key="fc_q")
min_score = c2.slider("Lowest score", 0, 100, 30, step=5, key="fc_min")
only_ok = c3.toggle("Can bid", value=True, key="fc_ok",
                    help="Hide forecasts set aside for a group you're not in.")
shown = [f for f in items if f.get("score", 0) >= min_score and (f.get("eligible", True) or not only_ok)
         and (not q or q.lower() in f"{f['title']} {f.get('agency') or ''}".lower())]

section("Best fits first", len(shown))
if not shown:
    st.info("Nothing matches these filters. Lower the lowest score or clear the filter.")
else:
    st.dataframe(pd.DataFrame([{
        "Score": f.get("score", 0),
        "Title": f["title"],
        "Agency": f.get("agency") or f.get("office"),
        "NAICS": f.get("naics"),
        "Value": f.get("value_text") or None,
        "Expected": f.get("award_date") or None,
        "Set-aside": f.get("set_aside") or None,
        "Why": "; ".join((f.get("ups") or [])[:2]) or "; ".join((f.get("downs") or [])[:1]),
        "Posted?": (f"/{DETAIL_PAGE.split('/')[-1].removesuffix('.py')}?id={f['posted']['notice_id']}"
                    if f.get("posted") else None),
    } for f in shown[:500]]), hide_index=True, width="stretch", height=min(560, 42 + 35 * len(shown[:500])),
        column_config={
            "Score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%d", width="small"),
            "Title": st.column_config.TextColumn(width="large"),
            "Posted?": st.column_config.LinkColumn(display_text="Open posting",
                                                   help="It's on SAM.gov now: open the posting page"),
        })
    st.caption("Scores use the same rules as postings (industry code, keywords, set-aside, place, agency), "
               "minus the deadline. Forecasts change: confirm dates and details with the agency.")

with st.expander("How to use forecasts"):
    st.markdown(
        "- **Reach out early.** Each forecast usually lists a point of contact or small business specialist. "
        "Ask about the plans, and tell them about your company. This is when you can still shape the buy.\n"
        "- **Look for the incumbent** on the Contracts Ending Soon page, the Competitors page, or a posting's Competition tab.\n"
        "- **Watch for 'Now posted'.** When the solicitation appears on SAM.gov, it shows here with a link.")

with st.expander(f"Imported files ({len(have)})"):
    for name, n, when in have:
        a, b = st.columns([4, 1], vertical_alignment="center")
        a.markdown(f"**{name}**: {n:,} rows · updated {(when or '')[:10]}")
        if b.button("Remove", key=f"fc_rm_{name}", type="tertiary"):
            forecasts.clear(name)
            st.rerun()
