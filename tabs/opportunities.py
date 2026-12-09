"""
Binaytara SEO Monitor — Tab: Opportunities
CTR candidates, striking distance, declining pages, growing content.
Pages of conferences that have already ended are left out of every list: their
traffic is expected to fall after the event, so they are not opportunities.
"""

import streamlit as st
import pandas as pd
from config import (
    CTR_OPP_MIN_IMPRESSIONS, CTR_OPP_MAX_CTR,
    STRIKING_BAND_PRESETS, STRIKING_MIN_IMPRESSIONS,
    DECLINE_MIN_CHANGE_PCT, DECLINE_MIN_PREV_USERS,
    GROWTH_MIN_CHANGE_PCT, GROWTH_MIN_CURR_USERS,
)
from data.processing import join_ga4_gsc, compare_page_traffic, aggregate_gsc_by_path, normalize_path
from data.conferences import is_ended
from export import to_excel_bytes, make_filename
from utils import touches_gsc_issue

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _how(text, title="ℹ️ How this works"):
    with st.expander(title):
        st.markdown(text)


def _num(v):
    v = pd.to_numeric(v, errors="coerce")
    return None if pd.isna(v) else float(v)


def diagnose(r):
    """Most likely reason a page lost users, from its Google numbers in both periods."""
    ic, ip = _num(r.get("gsc_impressions")), _num(r.get("gsc_impressions_prev"))
    pc, pp = _num(r.get("gsc_position")), _num(r.get("gsc_position_prev"))
    cc, cp = _num(r.get("gsc_clicks")), _num(r.get("gsc_clicks_prev"))
    tc, tp = _num(r.get("gsc_ctr")), _num(r.get("gsc_ctr_prev"))
    if ic is None and ip is None:
        return "No Google data for this page: check it is still live and indexed"
    if (ic or 0) == 0 and (ip or 0) > 0:
        return "Dropped out of Google results (0 impressions now): check indexing, redirects or removal"
    if pc is not None and pp is not None and pc - pp >= 3:
        return f"Ranking drop: average position {pp:.0f} → {pc:.0f}"
    if ip and ic is not None and ic < ip * 0.7:
        return f"Fewer Google impressions ({(ic - ip) / ip * 100:+.0f}%): less search demand or visibility"
    if tp and tc is not None and tc < tp * 0.7:
        return f"Lower click-through rate ({tp*100:.1f}% → {tc*100:.1f}%): check title/description or new SERP features"
    if cp and cc is not None and cc >= cp * 0.85:
        return "Google clicks steady: the drop is from other search engines or channels"
    return "Investigate further"


def render(dates: dict, traffic, section_filter: list, controls=None):
    """Main render function for the Opportunities tab."""
    from data.ga4 import fetch_page_traffic
    from data.gsc import fetch_gsc_page_summary

    curr_start, curr_end = dates["curr_start"], dates["curr_end"]
    prev_start, prev_end = dates["prev_start"], dates["prev_end"]
    show_comparison = dates.get("show_comparison", True)

    with st.spinner("Loading opportunity data..."):
        curr_pages = fetch_page_traffic(curr_start, curr_end, traffic)
        prev_pages = fetch_page_traffic(prev_start, prev_end, traffic) if show_comparison else pd.DataFrame()
        gsc_data = fetch_gsc_page_summary(curr_start, curr_end)
        gsc_prev = fetch_gsc_page_summary(prev_start, prev_end) if show_comparison else pd.DataFrame()

    if curr_pages.empty:
        st.warning("No data available for the selected date range.")
        return

    # ── Build merged dataset (pages that fell to 0 users are kept) ──
    table = compare_page_traffic(curr_pages, prev_pages)
    has_cmp = "users_change" in table.columns
    table = join_ga4_gsc(table, gsc_data)
    if not gsc_prev.empty:
        gp = aggregate_gsc_by_path(gsc_prev).rename(columns={
            "gsc_clicks": "gsc_clicks_prev", "gsc_impressions": "gsc_impressions_prev",
            "gsc_ctr": "gsc_ctr_prev", "gsc_position": "gsc_position_prev"})
        table["_join_path"] = table["page_path"].apply(normalize_path)
        table = table.merge(gp, on="_join_path", how="left").drop(columns=["_join_path"])

    if section_filter and "All Sections" not in section_filter:
        table = table[table["section"].isin(section_filter)]

    # ── Leave out ended conferences everywhere on this tab ──
    ended_mask = is_ended(table)
    n_ended = int(ended_mask.sum()) if len(ended_mask) else 0
    if n_ended:
        table = table[~ended_mask]
        st.info(f"🗓 {n_ended:,} pages of conferences that have already ended are left out of every list "
                "below: their traffic falls once the event is over, so they are not optimization "
                "opportunities. Upcoming conferences, courses and speaker pages stay in.")

    for c in ["gsc_impressions", "gsc_clicks", "gsc_ctr", "gsc_position"]:
        if c in table.columns:
            table[c] = pd.to_numeric(table[c], errors="coerce")

    # ── Section A: CTR Optimization ──────────────────────────
    st.subheader("🎯 CTR Optimization Candidates")
    st.caption(f"Pages with {CTR_OPP_MIN_IMPRESSIONS}+ Google impressions and CTR below "
               f"{CTR_OPP_MAX_CTR*100:.0f}%: improve the title and description first.")

    if table["gsc_impressions"].notna().any() if "gsc_impressions" in table.columns else False:
        ctr_df = table[
            (table["gsc_impressions"] >= CTR_OPP_MIN_IMPRESSIONS) &
            (table["gsc_ctr"].notna()) &
            (table["gsc_ctr"] < CTR_OPP_MAX_CTR)
        ].copy().sort_values("gsc_impressions", ascending=False)

        if not ctr_df.empty:
            def suggest_action(row):
                pos = row.get("gsc_position")
                if pos is None or pd.isna(pos):
                    return "Investigate: no position data"
                if pos < 5:
                    return f"Title + description: ranks well (pos {pos:.0f}) but people scroll past; make the snippet more compelling"
                if pos <= 10:
                    return f"Content depth + title/description: pos {pos:.0f} is page 1 but low; strengthen content and the snippet"
                if pos <= 20:
                    return f"Content overhaul: pos {pos:.0f} is page 2; the content needs to be much more comprehensive"
                return f"Major content gap: pos {pos:.0f} is far from page 1; check the page covers the topic fully"

            ctr_df["suggested_action"] = ctr_df.apply(suggest_action, axis=1)
            display = ctr_df[["page_path", "section", "gsc_impressions", "gsc_clicks", "gsc_ctr", "gsc_position", "suggested_action"]].copy()
            display.columns = ["Page", "Section", "Impressions", "Clicks", "CTR", "Avg Position", "Why + what to do"]
            display["CTR"] = display["CTR"] * 100   # fraction -> percent for display

            st.dataframe(display, width='stretch', hide_index=True,
                         column_config={
                             "Page": st.column_config.TextColumn(width="large"),
                             "CTR": st.column_config.NumberColumn(format="%.2f%%"),
                             "Avg Position": st.column_config.NumberColumn(format="%.1f"),
                         })
            _how("**Position < 5:** the page already ranks well, so the problem is the title/description "
                 "people see in Google. **Position 5–10:** both content and snippet need work. "
                 "**Position 11+:** the content itself must get stronger to rank higher. Position is "
                 "Search Console's impression-weighted average.", "ℹ️ How the suggestion works")

            meta = f"Binaytara SEO Monitor | CTR Opportunities | {curr_start} to {curr_end} | CTR in %"
            st.download_button("📥 Export CTR Candidates", data=to_excel_bytes(display, "CTR Opportunities", meta),
                               file_name=make_filename("ctr_opportunities", curr_start, curr_end), mime=XLSX)
        else:
            st.success("No CTR optimization candidates found. All high-impression pages have healthy CTR.")
    else:
        st.info("No Google Search Console data for these pages.")

    st.divider()

    # ── Section B: Striking Distance ─────────────────────────
    st.subheader("🎯 Striking Distance Pages")
    band_label = st.selectbox(
        "Striking-distance band", list(STRIKING_BAND_PRESETS.keys()), index=0,
        help="The agency standard is positions 11–20 (page two). 8–20 is a common wider "
             "variant; 4–15 is the AI-era version. Position here is an impression-weighted "
             "average, so treat the list as a shortlist to check rather than an exact rank.")
    band_min, band_max = STRIKING_BAND_PRESETS[band_label]
    st.caption(f"Pages whose average position is {band_min}–{band_max} with "
               f"{STRIKING_MIN_IMPRESSIONS}+ impressions: small improvements could move them up a page.")

    if "gsc_position" in table.columns:
        strike_df = table[
            (table["gsc_position"] >= band_min) &
            (table["gsc_position"] <= band_max) &
            (table["gsc_impressions"] >= STRIKING_MIN_IMPRESSIONS)
        ].copy()
        total_strike = len(strike_df)
        strike_df = strike_df.sort_values("gsc_impressions", ascending=False).head(30)

        if not strike_df.empty:
            strike_df["estimated_clicks_top3"] = (strike_df["gsc_impressions"] * 0.10).astype(int)
            strike_df["potential_gain"] = strike_df["estimated_clicks_top3"] - strike_df["gsc_clicks"].fillna(0).astype(int)

            display = strike_df[["page_path", "section", "gsc_position", "gsc_impressions", "gsc_clicks", "estimated_clicks_top3", "potential_gain"]].copy()
            display.columns = ["Page", "Section", "Avg Position", "Impressions", "Current Clicks", "Est. Clicks if Top 3", "Potential Gain"]

            st.dataframe(display, width='stretch', hide_index=True,
                         column_config={
                             "Page": st.column_config.TextColumn(width="large"),
                             "Avg Position": st.column_config.NumberColumn(format="%.1f"),
                         })
            st.caption(f"Top {len(display)} of {total_strike:,} pages by impressions.")
            _how("'Est. Clicks if Top 3' = impressions × 10%, a standard average CTR for top-3 results "
                 "on a classic results page. Where Google shows an AI Overview, real CTR is often 3–5%, "
                 "so the gain may be smaller for informational queries. Use it to decide what to work "
                 "on first, not as a forecast.", "ℹ️ How the estimate works")

            meta = f"Binaytara SEO Monitor | Striking Distance | {curr_start} to {curr_end}"
            st.download_button("📥 Export Striking Distance", data=to_excel_bytes(display, "Striking Distance", meta),
                               file_name=make_filename("striking_distance", curr_start, curr_end), mime=XLSX)
        else:
            st.success("No striking distance pages found with current thresholds.")
    else:
        st.info("No Google Search Console data for these pages.")

    st.divider()

    # ── Section C: Declining Pages ───────────────────────────
    if show_comparison and has_cmp:
        st.subheader("📉 Declining Pages That Need Attention")
        st.caption(f"Pages that lost more than {abs(DECLINE_MIN_CHANGE_PCT)*100:.0f}% of their users "
                   f"(at least {DECLINE_MIN_PREV_USERS} users before), including pages that fell to 0.")

        pct = pd.to_numeric(table["users_pct_change"], errors="coerce")
        decline_df = table[
            pct.notna() & (pct < DECLINE_MIN_CHANGE_PCT * 100) &
            (table["users_previous"] >= DECLINE_MIN_PREV_USERS)
        ].copy().sort_values("users_change", ascending=True)

        if not decline_df.empty:
            decline_df["likely_cause"] = decline_df.apply(diagnose, axis=1)
            display = decline_df[["page_path", "section", "users_current", "users_previous", "users_change", "users_pct_change", "likely_cause"]].copy()
            display.columns = ["Page", "Section", "Users (Current)", "Users (Previous)", "Change", "% Change", "Likely Cause"]

            st.dataframe(display, width='stretch', hide_index=True,
                         column_config={"Page": st.column_config.TextColumn(width="large"),
                                        "% Change": st.column_config.NumberColumn(format="%+.0f%%"),
                                        "Likely Cause": st.column_config.TextColumn(width="large")})
            issue = touches_gsc_issue(curr_start, curr_end) or touches_gsc_issue(prev_start, prev_end)
            _how("Likely cause compares the page's Google Search Console numbers in both periods, in this "
                 "order: dropped out of Google (0 impressions now) → ranking drop (position worse by 3+) → "
                 "fewer impressions (−30%+) → lower CTR (−30%+) → Google clicks steady (so the loss came "
                 "from other search engines or channels)."
                 + ("\n\n⚠️ These dates touch Search Console's logging issue, so causes based on impressions, "
                    "CTR or position may be wrong; clicks are fine." if issue else ""),
                 "ℹ️ How the likely cause is worked out")

            meta = f"Binaytara SEO Monitor | Declining Pages | Current: {curr_start} to {curr_end} | Previous: {prev_start} to {prev_end}"
            st.download_button("📥 Export Declining Pages", data=to_excel_bytes(display, "Declining Pages", meta),
                               file_name=make_filename("declining_pages", curr_start, curr_end), mime=XLSX)
        else:
            st.success("No significantly declining pages found. Traffic is stable or growing across the board.")

        st.divider()

    # ── Section D: Growing Content ───────────────────────────
    if show_comparison and has_cmp:
        st.subheader("📈 Growing Content to Double Down On")
        st.caption(f"Pages with more than {GROWTH_MIN_CHANGE_PCT*100:.0f}% user growth and at least "
                   f"{GROWTH_MIN_CURR_USERS} users now.")

        pct = pd.to_numeric(table["users_pct_change"], errors="coerce")
        growth_df = table[
            pct.notna() & (pct > GROWTH_MIN_CHANGE_PCT * 100) &
            (table["users_current"] >= GROWTH_MIN_CURR_USERS)
        ].copy().sort_values("users_pct_change", ascending=False)

        if not growth_df.empty:
            display = growth_df[["page_path", "section", "users_current", "users_previous", "users_pct_change"]].copy()
            display.columns = ["Page", "Section", "Users (Current)", "Users (Previous)", "% Change"]
            st.dataframe(display, width='stretch', hide_index=True,
                         column_config={"Page": st.column_config.TextColumn(width="large"),
                                        "% Change": st.column_config.NumberColumn(format="%+.0f%%")})
        else:
            st.info("No pages with significant growth found for the current thresholds.")

    st.caption("GA4 verification: Reports → Engagement → Landing Page → filter the channel → sort by Users")
