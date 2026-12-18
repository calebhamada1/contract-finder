"""About: what this is, where the data comes from, and what it is not."""

import streamlit as st

import state
from ui import page_header

page_header("About Contract Finder", "Find federal contracts worth your time, without reading every SAM.gov posting.",
            eyebrow="Help")

st.markdown("""
**What it does.** Every morning Contract Finder pulls the newest contract postings from SAM.gov, the official
U.S. government site for contract opportunities. It scores each one against your company profile, explains the
score in plain words, and puts the best ones on Today's Matches. You can track the ones you pursue on the
Pipeline board.

**Where the data comes from.**
- Contract postings: [SAM.gov Get Opportunities API](https://open.gsa.gov/api/get-opportunities-public-api/).
- Industry and product code names: [USAspending.gov](https://www.usaspending.gov) reference data.
- AI summaries (when you ask for them): Claude, by Anthropic. They are labeled as AI-written and link back to
  the posting on SAM.gov.

**What it is not.** This is not a government website and is not affiliated with SAM.gov or any agency. Always
check the official posting before you bid. Many Defense parts buys also appear on
[DLA DIBBS](https://www.dibbs.bsm.dla.mil/), and free help with bidding is available from your local
[APEX Accelerator](https://www.apexaccelerators.us/).
""")

usage = state.usage_summary(30)
if usage:
    with st.expander("Your usage in the last 30 days (stored only on this computer)"):
        st.dataframe([{"What": r["event"], "Count": r["n"]} for r in usage], hide_index=True, width="stretch")

import ai_briefs  # noqa: E402

spend = ai_briefs.spend_summary()
if spend["total_results"]:
    with st.expander("AI spend (from saved Claude answers)"):
        st.markdown(f"Today: **${spend['today_usd']:.4f}** for {spend['today_results']} answer(s)  \n"
                    f"All time: **${spend['total_usd']:.4f}** for {spend['total_results']} answer(s)  \n"
                    f"Each run stops at **${ai_briefs.spend_cap():.2f}** (AI_SPEND_CAP_USD). "
                    f"Model for quick briefs: `{ai_briefs.model()}`.")

notes = state.feedback_notes()
if notes:
    with st.expander(f"Feedback you saved ({len(notes)})"):
        for n in notes:
            st.markdown(f"**{n['at'][:16]}** · {n['page'] or 'site'}  \n{n['text']}")
