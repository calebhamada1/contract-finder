import streamlit as st

from company import CERTIFICATIONS, STATES, load_profile, parse_naics, save_profile, split_list
from db import get_conn
from scoring import score_all
from ui import page_header

page_header("Company Profile", "Contract Finder scores every new SAM.gov posting against this profile.", eyebrow="Settings")

profile = load_profile() or {}

if st.session_state.pop("profile_saved", False):
    st.success("Profile saved.")

with st.form("profile"):
    name = st.text_input("Company name *", value=profile.get("name", ""))
    description = st.text_area(
        "What does your company do?",
        value=profile.get("description", ""),
        help="A few sentences in plain words. Used later for AI matching and summaries.",
        height=100,
    )

    col1, col2 = st.columns(2)
    with col1:
        naics_text = st.text_area(
            "NAICS codes *",
            value=", ".join(profile.get("naics_codes", [])),
            help="Separate with commas or new lines. A shorter code matches everything under it: "
                 "5415 matches 541511, 541512, and so on.",
            placeholder="541511, 541512, 5416",
        )
    with col2:
        keywords_text = st.text_area(
            "Capability keywords",
            value=", ".join(profile.get("keywords", [])),
            help="Words or phrases that show up in postings you'd want: services, products, "
                 "technologies. Separate with commas or new lines.",
            placeholder="cybersecurity, help desk, cloud migration",
        )

    certifications = st.multiselect(
        "Certifications (set-asides you qualify for)",
        options=list(CERTIFICATIONS),
        default=[c for c in profile.get("set_asides", []) if c in CERTIFICATIONS],
        help="Postings set aside for a certification you don't hold will be scored down.",
    )

    states = st.multiselect(
        "States you work in",
        options=list(STATES),
        default=[s for s in profile.get("states", []) if s in STATES],
        format_func=lambda code: f"{STATES[code]} ({code})",
        help="Leave empty if you work anywhere in the US.",
    )

    st.markdown("**Contract size you go after** (optional)")
    c1, c2 = st.columns(2)
    min_size = c1.number_input("Minimum ($)", min_value=0, step=10_000,
                               value=int(profile.get("min_contract_size") or 0))
    max_size = c2.number_input("Maximum ($)", min_value=0, step=10_000,
                               value=int(profile.get("max_contract_size") or 0),
                               help="0 means no maximum.")
    st.caption("Most SAM.gov postings don't list a dollar value, so size is only a light signal.")

    submitted = st.form_submit_button("Save profile", type="primary")

if submitted:
    naics, bad_naics = parse_naics(naics_text)
    errors = []
    if not name.strip():
        errors.append("Enter a company name.")
    if not naics:
        errors.append("Enter at least one NAICS code.")
    if bad_naics:
        errors.append(f"These aren't NAICS codes (2 to 6 digits): {', '.join(bad_naics)}")
    if max_size and min_size > max_size:
        errors.append("Minimum contract size is bigger than the maximum.")

    if errors:
        for e in errors:
            st.error(e)
    else:
        save_profile(name, description, naics, split_list(keywords_text), certifications,
                     states, min_size, max_size)
        score_all()
        st.session_state["profile_saved"] = True
        st.rerun()

# Quick preview: how many of the saved postings match this profile's NAICS codes.
if profile.get("naics_codes"):
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0]
        clauses = " OR ".join("naics_code LIKE ?" for _ in profile["naics_codes"])
        hits = conn.execute(
            f"SELECT COUNT(*) FROM opportunities WHERE {clauses}",
            [f"{code}%" for code in profile["naics_codes"]],
        ).fetchone()[0]
    st.divider()
    st.metric("Postings in your NAICS codes", f"{hits:,}", help=f"Out of {total:,} postings in the database.")
