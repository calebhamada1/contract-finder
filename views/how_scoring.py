"""How the score works: the weights in plain words, so users can trust (and argue with) the number."""

import streamlit as st

from scoring import MAKER_BOOST_MAX, NO_FIT_CAP, NOT_ELIGIBLE_CAP, PART_NAMES, SOLE_SOURCE_CAP, WEIGHTS
from ui import page_header

page_header("How the score works", "Every posting gets a fit score from 0 to 100 for your company. "
            "Here is exactly how it is added up.", eyebrow="Help")

st.markdown("#### 1. Six parts add up to 100")
EXPLAIN = {
    "naics": "Your industry codes. An exact match with your primary code scores highest; a broader code you "
             "listed (like 5415) or a related industry scores less.",
    "psc": "The product or service code the agency picked. A match with your codes scores high. If you "
           "haven't listed any, every posting gets a small neutral credit.",
    "keywords": "Your capability keywords and machines/processes. A word in the title counts more than one "
                "in the description.",
    "set_aside": "A set-aside you qualify for scores full points; open competition scores about half.",
    "location": "Work in one of your states, or anywhere if you didn't pick states. A blank location gets "
                "half, because SAM.gov often leaves it empty.",
    "time": "Two weeks or more to respond is full points; less than 3 days is zero.",
}
st.dataframe(
    [{"Part": PART_NAMES[k], "Up to": WEIGHTS[k], "What it looks at": EXPLAIN[k]} for k in WEIGHTS],
    hide_index=True, width="stretch",
    column_config={"What it looks at": st.column_config.TextColumn(width="large"),
                   "Up to": st.column_config.NumberColumn(width="small")})

st.markdown("#### 2. Small adjustments, each with a reason you can see")
st.markdown(f"""
- **Defense-manufacturer boost, up to +{MAKER_BOOST_MAX}**, only for companies that make things (you listed a
  product code or a machine/process). It looks for a product buy, a Defense buyer, stock part numbers (NSNs),
  drawings and small quantities. An IT company never gets this boost.
- **Requirements check:** a security clearance you don't have (-10), a quality certification the posting asks
  for that isn't in your profile (-5 each, at most -10), a dollar amount outside your contract size (-5).
- **Your feedback, -10 to +10:** when you click *Not for me* or save postings, similar postings move down or up
  a little ("You passed on similar postings").
""")

st.markdown("#### 3. Caps that always win")
st.markdown(f"""
- Deadline passed: **0**.
- Set aside for a program you don't hold: at most **{NOT_ELIGIBLE_CAP}**, plus a **Not eligible** badge. These are
  hidden from Today's Matches unless you turn on *Show not eligible*.
- No industry, product or keyword fit at all: at most **{NO_FIT_CAP}**, however well the rest lines up.
- Sole-source wording ("intent to sole source", "only one responsible source"): at most **{SOLE_SOURCE_CAP}**,
  with a warning. You can still send a capability statement if you could do the work.
""")

st.markdown("#### 4. What it doesn't do")
st.markdown("""
- Award notices and justifications are never scored: nobody can bid on them.
- Scores are worked out when new postings arrive each morning and when you save your profile, never while a
  page loads.
- The score is a starting point for your judgment, not a prediction of winning. Always read the posting on
  SAM.gov before you bid.
""")
st.page_link("views/profile.py", label="Change what the score looks at in your Company Profile",
             icon=":material/apartment:")
