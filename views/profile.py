"""Company profile: a guided 4-step setup the first time, then a tabbed editor.

Both use the same fields. NAICS and PSC pickers search by name, because nobody knows
their codes by heart: typing "machine" shows "332710 Machine Shops".
"""

import streamlit as st

from codes import all_naics, all_psc
from company import (CERTIFICATIONS, PROCESSES, QUALITY_CERTS, STATES, load_profile, save_profile,
                     save_profile_extras, split_list)
from db import get_conn
from scoring import score_all
from ui import page_header

STEPS = ["What you do", "Your codes", "Certifications", "Where and limits"]

profile = load_profile() or {}
NAICS = all_naics()
PSC = all_psc()


def code_options(table: dict, chosen: list[str]) -> list[str]:
    """All known codes, plus any saved code we don't have a name for (so it isn't lost)."""
    return list(table) + [c for c in chosen if c not in table]


def fmt(table: dict):
    return lambda c: f"{c} {table[c]}" if c in table else c


# The draft holds answers while the user moves between steps (widgets forget values
# when they aren't on screen, so we keep our own copy).
if "draft" not in st.session_state:
    p = profile
    st.session_state.draft = {
        "name": p.get("name", ""), "description": p.get("description", "") or "",
        "keywords": ", ".join(p.get("keywords", [])), "processes": p.get("processes", []),
        "naics": p.get("naics_codes", []), "primary": p.get("primary_naics"), "psc": p.get("psc_codes", []),
        "certs": [c for c in p.get("set_asides", []) if c in CERTIFICATIONS],
        "quality": [c for c in p.get("quality_certs", []) if c in QUALITY_CERTS],
        "clearance": bool(p.get("has_clearance")),
        "states": [s for s in p.get("states", []) if s in STATES],
        "min": int(p.get("min_contract_size") or 0), "max": int(p.get("max_contract_size") or 0),
        "ex_words": ", ".join(p.get("exclude_words", [])), "ex_agencies": ", ".join(p.get("exclude_agencies", [])),
    }
d = st.session_state.draft


# ---- Fields, one function per step (used by the wizard and the editor) -------
def step_what(k: str) -> None:
    d["name"] = st.text_input("Company name *", value=d["name"], key=f"{k}name",
                              placeholder="e.g. Harbor Precision Machining")
    d["description"] = st.text_area("What does your company do?", value=d["description"], key=f"{k}desc",
                                    height=90, placeholder="A few plain sentences. Claude uses this for summaries.")
    d["keywords"] = st.text_area(
        "Capability keywords", value=d["keywords"], key=f"{k}kw", height=80,
        placeholder="help desk, cybersecurity, machined parts, brackets",
        help="Words that show up in postings you'd want: services, products, technologies. Commas or new lines.")
    d["processes"] = st.multiselect(
        "Machines and processes (if you make things)", sorted(set(PROCESSES) | set(d["processes"])),
        default=d["processes"], key=f"{k}proc", accept_new_options=True,
        placeholder="CNC machining, welding, composites...",
        help="Only companies that make things get the defense-manufacturer boost. Type to add your own.")


def step_codes(k: str) -> None:
    d["naics"] = st.multiselect(
        "Industry codes (NAICS) *", code_options(NAICS, d["naics"]), default=d["naics"], key=f"{k}naics",
        format_func=fmt(NAICS), placeholder="Type a word, e.g. machine, software, janitorial",
        help="Search by name or number. A shorter code (like 5415) matches everything under it.")
    primary_opts = d["naics"] or ([d["primary"]] if d["primary"] else [])
    if primary_opts:
        idx = primary_opts.index(d["primary"]) if d["primary"] in primary_opts else 0
        d["primary"] = st.selectbox("Primary NAICS", primary_opts, index=idx, key=f"{k}primary",
                                    format_func=fmt(NAICS), help="Your main line of work. A match scores highest.")
    d["psc"] = st.multiselect(
        "Product and service codes (PSC)", code_options(PSC, d["psc"]), default=d["psc"], key=f"{k}psc",
        format_func=fmt(PSC), placeholder="Type a word, e.g. bearings, IT support, fasteners",
        help="What agencies call the thing they buy. Two-digit codes (like 53 Hardware) cover a whole group. "
             "Codes starting with a number are products.")


def step_certs(k: str) -> None:
    d["certs"] = st.multiselect(
        "Set-aside programs you qualify for", list(CERTIFICATIONS), default=d["certs"], key=f"{k}certs",
        help="Postings set aside for a program you don't hold get a Not eligible badge and are hidden from "
             "Matches by default.")
    d["quality"] = st.multiselect("Quality and security certifications", QUALITY_CERTS, default=d["quality"],
                                  key=f"{k}quality", help="When a posting asks for one you don't have, the score "
                                                          "says so.")
    d["clearance"] = st.checkbox("We have a security clearance (facility or staff)", value=d["clearance"],
                                 key=f"{k}clear")


def step_where(k: str) -> None:
    d["states"] = st.multiselect("States you work in", list(STATES), default=d["states"], key=f"{k}states",
                                 format_func=lambda s: f"{STATES[s]} ({s})", placeholder="Anywhere in the US",
                                 help="Leave empty if you work anywhere.")
    c1, c2 = st.columns(2)
    d["min"] = c1.number_input("Smallest contract you want ($)", min_value=0, step=10_000, value=d["min"],
                               key=f"{k}min")
    d["max"] = c2.number_input("Largest contract you can take ($)", min_value=0, step=10_000, value=d["max"],
                               key=f"{k}max", help="0 means no limit.")
    st.caption("Most postings don't list a value, so size only matters when one is written in the text.")
    d["ex_words"] = st.text_input("Never show me postings with these words", value=d["ex_words"], key=f"{k}exw",
                                  placeholder="janitorial, food service")
    d["ex_agencies"] = st.text_input("Never show me these agencies", value=d["ex_agencies"], key=f"{k}exa",
                                     placeholder="e.g. Forest Service")


STEP_FUNCS = [step_what, step_codes, step_certs, step_where]


def problems() -> list[str]:
    errors = []
    if not d["name"].strip():
        errors.append("Enter a company name (step 1).")
    if not d["naics"]:
        errors.append("Pick at least one NAICS code (step 2).")
    if d["max"] and d["min"] > d["max"]:
        errors.append("The smallest contract is bigger than the largest.")
    return errors


def save() -> bool:
    errors = problems()
    for e in errors:
        st.error(e)
    if errors:
        return False
    with st.spinner("Saving and re-scoring every posting..."):
        save_profile(d["name"], d["description"], d["naics"], split_list(d["keywords"]), d["certs"],
                     d["states"], d["min"], d["max"])
        save_profile_extras(primary_naics=d["primary"] or (d["naics"][0] if d["naics"] else None),
                            psc_codes=d["psc"], processes=d["processes"], quality_certs=d["quality"],
                            has_clearance=d["clearance"], exclude_words=split_list(d["ex_words"]),
                            exclude_agencies=split_list(d["ex_agencies"]))
        score_all()
    return True


# ---- First run: guided setup -------------------------------------------------
wizard = not profile or st.session_state.get("wizard_on")
if wizard:
    step = st.session_state.setdefault("wizard_step", 0)
    page_header("Set up your company", "Four short steps. You can change any of this later.", eyebrow="Get started")
    st.progress((step + 1) / len(STEPS), text=f"Step {step + 1} of {len(STEPS)}: {STEPS[step]}")
    with st.container(border=True):
        STEP_FUNCS[step](f"w{step}_")
    back, _, nxt = st.columns([1, 3, 1.4])
    if step > 0 and back.button("Back", icon=":material/arrow_back:", width="stretch"):
        st.session_state.wizard_step -= 1
        st.rerun()
    if step < len(STEPS) - 1:
        if nxt.button("Next", type="primary", icon=":material/arrow_forward:", width="stretch"):
            st.session_state.wizard_step += 1
            st.rerun()
    elif nxt.button("Save and find matches", type="primary", icon=":material/check:", width="stretch"):
        if save():
            st.session_state.pop("wizard_on", None)
            st.session_state.wizard_step = 0
            st.session_state.pop("draft", None)
            st.toast("Profile saved. Your matches are ready.", icon=":material/check_circle:")
            st.switch_page("views/matches.py")
    if profile and st.button("Cancel setup", type="tertiary"):
        st.session_state.pop("wizard_on", None)
        st.session_state.pop("draft", None)
        st.rerun()
    st.stop()

# ---- Returning user: tabbed editor --------------------------------------------
page_header("Company Profile", "Contract Finder scores every SAM.gov posting against this profile.",
            eyebrow="Settings")
if st.session_state.pop("profile_saved", False):
    st.success("Profile saved. Every posting was re-scored.", icon=":material/check_circle:")

tabs = st.tabs([f"{i + 1}. {name}" for i, name in enumerate(STEPS)])
for i, tab in enumerate(tabs):
    with tab:
        STEP_FUNCS[i](f"e{i}_")

c1, c2 = st.columns([1, 3], vertical_alignment="center")
if c1.button("Save profile", type="primary", icon=":material/save:", width="stretch"):
    if save():
        st.session_state["profile_saved"] = True
        st.session_state.pop("draft", None)
        st.rerun()
if c2.button("Run guided setup again", type="tertiary", icon=":material/restart_alt:"):
    st.session_state.wizard_on = True
    st.session_state.wizard_step = 0
    st.rerun()

# Quick preview: how many saved postings fall under these NAICS codes.
if profile.get("naics_codes"):
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0]
        clauses = " OR ".join("naics_code LIKE ?" for _ in profile["naics_codes"])
        hits = conn.execute(f"SELECT COUNT(*) FROM opportunities WHERE {clauses}",
                            [f"{code}%" for code in profile["naics_codes"]]).fetchone()[0]
    st.divider()
    st.metric("Postings in your NAICS codes", f"{hits:,}", help=f"Out of {total:,} postings in the database.")
