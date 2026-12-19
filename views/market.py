from collections import Counter
from datetime import date, timedelta

import plotly.graph_objects as go
import streamlit as st

from clean import department_name
from company import STATES, load_profile
from db import get_conn
from pipeline import statuses_for
from queries import list_filters
from scoring import days_until, parse_deadline
from ui import agency_parts, page_header, render_card, tiles

page_header("Market Map", "Where federal work is being posted, who is buying, and what they're buying.",
            eyebrow="Explore")

profile = load_profile()

# Sequential blue ramp (light = few postings, dark = many). One hue, so it reads in any color vision.
RAMP = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
INK_2, GRID, BLUE = "#5f6672", "#e7e7e7", "#257de0"
FONT = dict(family="Inter, Segoe UI, sans-serif", size=13, color="#191919")

# NAICS 2-digit sectors (public Census definitions), for the Industries tab.
SECTORS = {
    "11": "Agriculture", "21": "Mining & Oil/Gas", "22": "Utilities", "23": "Construction",
    "31": "Manufacturing", "32": "Manufacturing", "33": "Manufacturing", "42": "Wholesale Trade",
    "44": "Retail", "45": "Retail", "48": "Transportation", "49": "Transportation & Warehousing",
    "51": "Information", "52": "Finance & Insurance", "53": "Real Estate & Leasing",
    "54": "Professional & Technical Services", "55": "Management of Companies",
    "56": "Admin, Support & Waste Services", "61": "Education", "62": "Health Care",
    "71": "Arts & Recreation", "72": "Lodging & Food Services", "81": "Other Services",
    "92": "Public Administration",
}

# ---- Filters (one row, above everything) -----------------------------------
with get_conn() as conn:
    last_pull = conn.execute("SELECT posted_from FROM pull_log ORDER BY id DESC LIMIT 1").fetchone()

WINDOWS = {"Latest pull": None, "Last 7 days": 7, "Last 30 days": 30, "Everything": 3650}
SCOPES = ["All postings", "My matches (50+)", "Strong matches (70+)"]
f1, f2, f3 = st.columns([3, 3, 2], vertical_alignment="bottom")
window = f1.selectbox("Posted", list(WINDOWS))
scope = f2.selectbox("Show", SCOPES if profile else SCOPES[:1])
show_closed = f3.toggle("Show closed", help="Include postings whose deadline has passed or that SAM marked inactive.")

since = (last_pull["posted_from"] if last_pull else str(date.today() - timedelta(days=1))) \
    if WINDOWS[window] is None else str(date.today() - timedelta(days=WINDOWS[window]))
min_score = {"All postings": None, "My matches (50+)": 50, "Strong matches (70+)": 70}[scope]

sql = """SELECT o.*, m.fit_score, m.reasons FROM opportunities o
         LEFT JOIN matches m ON m.opportunity_id = o.notice_id AND m.company_id = ?
         WHERE substr(o.posted_date, 1, 10) >= ?"""
sql += list_filters(show_closed=show_closed)
params: list = [profile["id"] if profile else -1, since]
if min_score is not None:
    sql += " AND m.fit_score >= ?"
    params.append(min_score)
with get_conn() as conn:
    rows = conn.execute(sql, params).fetchall()

# ---- Headline numbers ------------------------------------------------------
from datetime import datetime, timezone  # noqa: E402

now = datetime.now(timezone.utc)
located = [r for r in rows if r["pop_state"] in STATES]
due_week = sum(1 for r in rows if (d := parse_deadline(r["response_deadline"])) and 0 <= days_until(d, now) <= 7)
strong = sum(1 for r in rows if (r["fit_score"] or 0) >= 70)

tiles([("Postings", f"{len(rows):,}", None), ("On the map", f"{len(located):,}", None),
       ("Strong", f"{strong:,}" if profile else "–", None), ("Due soon", f"{due_week:,}", None)])
st.caption("On the map = postings that list a place of performance. Strong = fit score 70+ for your profile. "
           "Due soon = due within 7 days.")


def style_bar(fig: go.Figure, height: int) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=8, r=56, t=8, b=8), font=FONT, plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff", bargap=0.35, barcornerradius=4, showlegend=False,
        hoverlabel=dict(bgcolor="#ffffff", bordercolor="#e5e8ee", font=FONT),
    )
    fig.update_xaxes(showgrid=True, gridcolor=GRID, zeroline=False, tickfont=dict(color=INK_2), linecolor="#c2c2c2")
    fig.update_yaxes(showgrid=False, tickfont=dict(color="#191919"), ticksuffix="  ")
    return fig


CHART_CONFIG = {"displayModeBar": False}

tab_map, tab_agency, tab_industry, tab_trend = st.tabs(
    [":material/map: Map", ":material/account_balance: Agencies", ":material/category: Industries",
     ":material/show_chart: Trends"])

# ---- Map -------------------------------------------------------------------
with tab_map:
    by_state = Counter(r["pop_state"] for r in located)
    strong_by_state = Counter(r["pop_state"] for r in located if (r["fit_score"] or 0) >= 70)
    if not by_state:
        st.info("No postings with a location for these filters.")
    else:
        codes = sorted(by_state)
        counts = [by_state[c] for c in codes]
        hover = [f"<b>{STATES[c]}</b><br>{by_state[c]:,} posting{'s' if by_state[c] != 1 else ''}"
                 + (f"<br>{strong_by_state[c]} strong match{'es' if strong_by_state[c] != 1 else ''}"
                    if profile else "") for c in codes]
        fig = go.Figure(go.Choropleth(
            locations=codes, z=counts, locationmode="USA-states",
            colorscale=[[i / (len(RAMP) - 1), c] for i, c in enumerate(RAMP)], zmin=0,
            marker_line_color="#ffffff", marker_line_width=1.2,
            text=hover, hovertemplate="%{text}<extra></extra>",
            selected=dict(marker=dict(opacity=1)), unselected=dict(marker=dict(opacity=0.45)),
            colorbar=dict(title=dict(text="Postings", font=dict(size=12, color=INK_2), side="top"),
                          orientation="h", thickness=8, len=0.35, x=0.98, xanchor="right", y=0.02,
                          yanchor="bottom", outlinewidth=0, tickfont=dict(color=INK_2, size=11)),
        ))
        fig.update_geos(scope="usa", showlakes=False, bgcolor="#ffffff", showland=True, landcolor="#f1f3f6",
                        subunitcolor="#ffffff")
        fig.update_layout(height=430, margin=dict(l=0, r=0, t=0, b=0), font=FONT, paper_bgcolor="#ffffff",
                          dragmode=False, clickmode="event+select", hoverlabel=dict(bgcolor="#ffffff", bordercolor="#e5e8ee", font=FONT))
        event = st.plotly_chart(fig, on_select="rerun", selection_mode="points", key="state_map",
                                config=CHART_CONFIG, width="stretch")
        st.caption(f"Click a state to see its postings. {len(rows) - len(located):,} postings have no "
                   "location listed on SAM.gov and aren't on the map.")

        picked = None
        points = (event.selection or {}).get("points", []) if event else []
        if points:
            picked = points[0].get("location")
        state_choice = st.selectbox(
            "Postings in", ["Pick a state"] + sorted(codes, key=lambda c: -by_state[c]),
            index=(1 + sorted(codes, key=lambda c: -by_state[c]).index(picked)) if picked in by_state else 0,
            format_func=lambda c: c if c == "Pick a state" else f"{STATES[c]} ({by_state[c]})",
        )
        if state_choice != "Pick a state":
            in_state = sorted((r for r in located if r["pop_state"] == state_choice),
                              key=lambda r: (r["fit_score"] or 0), reverse=True)
            st.markdown(f"**{len(in_state)} posting{'s' if len(in_state) != 1 else ''} in "
                        f"{STATES[state_choice]}**, best fit first")
            saved = statuses_for(profile["id"]) if profile else {}
            for r in in_state[:25]:
                render_card(r, company_id=profile["id"] if profile else None, status=saved.get(r["notice_id"]))
            if len(in_state) > 25:
                st.caption(f"Showing the top 25. Use All Postings to see all {len(in_state)}.")

        with st.expander("Table view"):
            st.dataframe([{"State": STATES[c], "Postings": by_state[c], "Strong matches": strong_by_state[c]}
                          for c in sorted(codes, key=lambda c: -by_state[c])], hide_index=True, width="stretch")

# ---- Agencies --------------------------------------------------------------
with tab_agency:
    by_agency = Counter(department_name((agency_parts(r) or ["Unknown agency"])[0]) for r in rows)
    top = by_agency.most_common(12)[::-1]
    if top:
        fig = go.Figure(go.Bar(x=[n for _, n in top], y=[a for a, _ in top], orientation="h", marker_color=BLUE,
                               text=[f"{n:,}" for _, n in top], textposition="outside", cliponaxis=False,
                               textfont=dict(color=INK_2, size=12),
                               hovertemplate="<b>%{y}</b><br>%{x:,} postings<extra></extra>"))
        st.markdown("**Top buying departments**")
        st.plotly_chart(style_bar(fig, 40 * len(top) + 40), config=CHART_CONFIG, width="stretch")
        st.page_link("views/competitors.py", label="Who wins contracts in your industry codes",
                     icon=":material/groups:")
        with st.expander("Table view"):
            st.dataframe([{"Department": a, "Postings": n} for a, n in by_agency.most_common()],
                         hide_index=True, width="stretch")

# ---- Industries --------------------------------------------------------------
with tab_industry:
    by_sector = Counter(SECTORS.get((r["naics_code"] or "")[:2], "Not listed") for r in rows)
    top = by_sector.most_common(12)[::-1]
    if top:
        fig = go.Figure(go.Bar(x=[n for _, n in top], y=[s for s, _ in top], orientation="h", marker_color=BLUE,
                               text=[f"{n:,}" for _, n in top], textposition="outside", cliponaxis=False,
                               textfont=dict(color=INK_2, size=12),
                               hovertemplate="<b>%{y}</b><br>%{x:,} postings<extra></extra>"))
        st.markdown("**Postings by industry (NAICS sector)**")
        st.plotly_chart(style_bar(fig, 40 * len(top) + 40), config=CHART_CONFIG, width="stretch")
        with st.expander("Table view"):
            st.dataframe([{"Industry": s, "Postings": n} for s, n in by_sector.most_common()],
                         hide_index=True, width="stretch")

# ---- Trends ------------------------------------------------------------------
with tab_trend:
    by_day = Counter((r["posted_date"] or "")[:10] for r in rows if r["posted_date"])
    days = sorted(by_day)
    if days:
        fig = go.Figure(go.Bar(x=days, y=[by_day[d] for d in days], marker_color=BLUE,
                               hovertemplate="<b>%{x|%b %d, %Y}</b><br>%{y:,} postings<extra></extra>"))
        fig = style_bar(fig, 340)
        fig.update_xaxes(showgrid=False, type="date", tickformat="%b %d")
        fig.update_yaxes(showgrid=True, gridcolor=GRID, tickfont=dict(color=INK_2), ticksuffix="")
        st.markdown("**Postings by day posted**")
        st.plotly_chart(fig, config=CHART_CONFIG, width="stretch")
        st.caption("This fills in as the daily pull collects more history.")
        with st.expander("Table view"):
            st.dataframe([{"Date": d, "Postings": by_day[d]} for d in days], hide_index=True, width="stretch")
