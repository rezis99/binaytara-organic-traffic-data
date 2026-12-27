"""
Binaytara SEO Monitor v3.2 — Main Application
"""
import streamlit as st
import pandas as pd
from datetime import date, timedelta
from config import (
    DATE_PRESETS, DATA_LAG_DAYS, DEFAULT_PRESET, BRAND_NAVY, BRAND_GREEN, BRAND_RED,
    SECTIONS, DEFAULT_SECTION, GRANULARITY_OPTIONS, SMOOTHING_OPTIONS, CHANNEL_OPTIONS,
)

st.set_page_config(page_title="Binaytara SEO Monitor", page_icon="📊",
                   layout="wide", initial_sidebar_state="expanded")

# Keep saved Google answers in the Google Sheet too, so a reboot does not start from empty.
try:
    from data import sheet_cache as _sheet_cache
    _sheet_cache.enable()
except Exception:
    pass
st.markdown(f"""<style>
.stMetric {{ background:{BRAND_NAVY}08; padding:12px 16px; border-radius:8px; border-left:4px solid {BRAND_NAVY}; }}
.stTabs [data-baseweb="tab"] {{ padding:8px 18px; font-weight:500; }}
div[data-testid="stMetricValue"] {{ font-size:1.5rem; font-weight:600; }}
</style>""", unsafe_allow_html=True)

# ── Sidebar ───────────────────────────────────────────────────────
with st.sidebar:
    st.markdown(f'<h2 style="color:{BRAND_NAVY};margin-bottom:0;">📊 Binaytara</h2>', unsafe_allow_html=True)
    st.markdown('<p style="color:#666;font-size:13px;margin-top:0;">SEO Monitor v3.2</p>', unsafe_allow_html=True)
    st.divider()

    st.markdown("**📅 Date range**")
    all_presets = list(DATE_PRESETS.keys()) + ["Specific dates"]
    preset = st.selectbox("Period", all_presets,
                          index=list(DATE_PRESETS.keys()).index(DEFAULT_PRESET))
    today = date.today()
    safe_end = today - timedelta(days=DATA_LAG_DAYS)

    if preset == "Custom":
        a,b = st.columns(2)
        with a: curr_start = st.date_input("Current start", value=safe_end-timedelta(days=27), max_value=safe_end)
        with b: curr_end = st.date_input("Current end", value=safe_end, max_value=safe_end)
        c,d = st.columns(2)
        with c: prev_start = st.date_input("Compare start",
                    value=curr_start-timedelta(days=(curr_end-curr_start).days+1), max_value=safe_end)
        with d: prev_end = st.date_input("Compare end", value=curr_start-timedelta(days=1), max_value=safe_end)
    elif preset == "Specific dates":
        st.caption("Compare two specific dates (e.g., Oct 30 vs Nov 13)")
        a,b = st.columns(2)
        with a: date_a = st.date_input("Date A", value=safe_end-timedelta(days=14), max_value=safe_end)
        with b: date_b = st.date_input("Date B", value=safe_end, max_value=safe_end)
        curr_start, curr_end = date_b, date_b
        prev_start, prev_end = date_a, date_a
        st.caption(f"Comparing {date_a} vs {date_b}")
    else:
        days = DATE_PRESETS[preset]
        curr_end = safe_end
        curr_start = safe_end - timedelta(days=days-1)
        compare_to = st.radio("Compare with", ["Previous period", "Same period last year"],
                              horizontal=True,
                              help="Same period last year = 52 weeks earlier, so weekdays line up "
                                   "(useful for seasonal pages such as conferences).")
        if compare_to == "Same period last year":
            prev_start, prev_end = curr_start - timedelta(weeks=52), curr_end - timedelta(weeks=52)
        else:
            prev_end = curr_start - timedelta(days=1)
            prev_start = prev_end - timedelta(days=days-1)
        st.caption(f"Current: {curr_start} to {curr_end}")
        st.caption(f"Compare: {prev_start} to {prev_end}")

    dates = {"curr_start": str(curr_start), "curr_end": str(curr_end),
             "prev_start": str(prev_start), "prev_end": str(prev_end)}
    show_comparison = st.checkbox("Compare with previous period", value=True)
    dates["show_comparison"] = show_comparison
    st.divider()

    st.markdown("**📈 Chart controls**")
    granularity = st.radio("Granularity", GRANULARITY_OPTIONS, index=0, horizontal=True)
    smoothing = st.selectbox("Smoothing (daily only)", SMOOTHING_OPTIONS, index=0)
    st.divider()

    # Traffic type: multi-select from GA4 channel groups
    st.markdown("**📊 Traffic channels**")
    selected_channels = st.multiselect(
        "Show these channels", CHANNEL_OPTIONS, default=["Organic Search"],
        help="GA4 channel groups. 'Organic Search' = all search engines. Every GA4 number "
             "(users, sessions, pages, sections, countries) counts only the channels picked "
             "here. Search Console numbers (clicks, impressions, CTR, position) are always "
             "Google Search only.")
    if not selected_channels:
        selected_channels = ["Organic Search"]

    # Passed to every GA4 fetch: exactly the channels picked (see data.ga4._traffic_filter).
    traffic = tuple(selected_channels)

    # Build human-readable label
    if len(selected_channels) == 1:
        traffic_label = selected_channels[0]
    elif len(selected_channels) <= 3:
        traffic_label = " + ".join(selected_channels)
    else:
        traffic_label = f"{len(selected_channels)} channels"
    controls = {"granularity": granularity, "smoothing": smoothing,
                "selected_channels": selected_channels, "traffic_label": traffic_label}
    st.caption(f"Showing: {traffic_label}")
    st.divider()

    st.markdown("**🏷 Sections**")
    section_names = ["All Sections"] + [s["name"] for s in SECTIONS] + [DEFAULT_SECTION]
    section_filter = st.multiselect("Study these sections", section_names, default=["All Sections"])
    if not section_filter: section_filter = ["All Sections"]
    st.divider()

    if st.button("🔄 Refresh data", width='stretch'):
        st.cache_data.clear(); st.rerun()
    st.divider()
    st.caption(f"Data as of: {safe_end} (recent {DATA_LAG_DAYS} days excluded)")
    try:
        from data.store import summary as _store_summary
        from data import sheet_cache as _sc
        _n, _mb, _ = _store_summary()
        _sn, _ = _sc.stats()
        st.caption(f"Saved: {_n:,} Google answers on disk ({_mb:.1f} MB)"
                   + (f", {_sn:,} in the Google Sheet (kept after restarts)" if _sn is not None else "")
                   + ", reused instead of re-fetching")
    except Exception:
        pass

# ── Lazy MTD ──────────────────────────────────────────────────────
from utils import mtd_ranges
mtd = mtd_ranges(DATA_LAG_DAYS)
with st.expander(f"📅 **Month-to-date: {mtd['month_name']}** — day {mtd['safe_day']} of "
                 f"{mtd['days_in_month']} ({mtd['days_remaining']} remaining)", expanded=False):
    try:
        from data.ga4 import fetch_users_total_ga4
        from data.gsc import fetch_gsc_daily_totals
        # GA4 users: query each range directly (dimensionless) so GA4 returns its own
        # deduplicated count — summing daily totals would double-count repeat visitors.
        tu = fetch_users_total_ga4(mtd["this_start"], mtd["this_end"], traffic)
        pu = fetch_users_total_ga4(mtd["last_mtd_start"], mtd["last_mtd_end"], traffic)
        fu = fetch_users_total_ga4(mtd["last_full_start"], mtd["last_full_end"], traffic)
        # GSC clicks: a plain count, not a unique-person metric, so summing daily is accurate.
        mtd_gsc = fetch_gsc_daily_totals(mtd["this_start"], mtd["this_end"])
        prev_gsc = fetch_gsc_daily_totals(mtd["last_mtd_start"], mtd["last_mtd_end"])
        full_gsc = fetch_gsc_daily_totals(mtd["last_full_start"], mtd["last_full_end"])
        def _s(df,c): return int(pd.to_numeric(df[c],errors="coerce").fillna(0).sum()) if not df.empty and c in df.columns else 0
        tc=_s(mtd_gsc,"clicks"); pc_=_s(prev_gsc,"clicks"); fc=_s(full_gsc,"clicks")
        proj_u=int(tu/mtd["days_elapsed"]*mtd["days_in_month"]) if mtd["days_elapsed"] else 0
        proj_c=int(tc/mtd["days_elapsed"]*mtd["days_in_month"]) if mtd["days_elapsed"] else 0
        def _cp(c,p):
            if not p: return ""
            d=(c-p)/p*100; color=BRAND_GREEN if d>=0 else BRAND_RED
            return f' <span style="color:{color};font-weight:600;">({d:+.0f}%)</span>'
        m1,m2,m3,m4=st.columns(4)
        with m1:
            st.markdown(f"**GA4 users ({traffic_label})**")
            st.markdown(f"This month: **{tu:,}**{_cp(tu,pu)}", unsafe_allow_html=True)
            st.markdown(f"{mtd['prev_month_name']} day {mtd['safe_day']}: {pu:,}")
        with m2:
            st.markdown("**GSC clicks (Google)**")
            st.markdown(f"This month: **{tc:,}**{_cp(tc,pc_)}", unsafe_allow_html=True)
            st.markdown(f"{mtd['prev_month_name']} day {mtd['safe_day']}: {pc_:,}")
        with m3:
            st.markdown("**Projected month-end**")
            st.markdown(f"Users: **{proj_u:,}**{_cp(proj_u,fu)}", unsafe_allow_html=True)
            st.markdown(f"Clicks: **{proj_c:,}**{_cp(proj_c,fc)}", unsafe_allow_html=True)
        with m4:
            st.markdown(f"**{mtd['prev_month_name']} actual**")
            st.markdown(f"Users: {fu:,}"); st.markdown(f"Clicks: {fc:,}")
        st.caption(f"GA4 user figures are true deduplicated totals for each exact date range (match GA4 "
                   f"Explore for the same range and filter). GSC clicks are summed from daily values "
                   f"(valid, since clicks aren't a unique-person metric). "
                   f"Pace = total so far ÷ {mtd['days_elapsed']} days × {mtd['days_in_month']} days — "
                   f"the projection itself is an estimate, not a dedup total, since it assumes the rest "
                   f"of the month behaves like the days so far. Last included day: {mtd['this_end']}.")
    except Exception as e:
        st.warning(f"Could not load MTD: {e}. Click Refresh to retry.")

# ── Header ────────────────────────────────────────────────────────
from utils import fmt_range, touches_gsc_issue
from config import GSC_LOGGING_ISSUE
scope = "All sections" if "All Sections" in section_filter else " + ".join(section_filter)
st.markdown(f'<h1 style="color:{BRAND_NAVY};font-size:1.7rem;margin-bottom:2px;">Binaytara SEO Monitor</h1>',
            unsafe_allow_html=True)
period_line = f'📅 <b>{fmt_range(dates["curr_start"], dates["curr_end"])}</b>'
if show_comparison:
    period_line += f' &nbsp;compared with&nbsp; <b>{fmt_range(dates["prev_start"], dates["prev_end"])}</b>'
st.markdown(f'<p style="color:#333;font-size:14px;margin:0 0 2px 0;">{period_line}</p>'
            f'<p style="color:#666;font-size:13px;margin-top:0;">Channels: {traffic_label} · '
            f'Sections: {scope} · Charts: {granularity.lower()}</p>', unsafe_allow_html=True)
if touches_gsc_issue(dates["curr_start"], dates["curr_end"]) or (
        show_comparison and touches_gsc_issue(dates["prev_start"], dates["prev_end"])):
    st.warning(f"⚠️ Part of these dates falls in Google Search Console's logging issue "
               f"({fmt_range(*GSC_LOGGING_ISSUE)}): **impressions, CTR and average position are "
               f"unreliable there**, so their changes may not be real. Clicks and all GA4 numbers are fine.")

# ── Tabs ──────────────────────────────────────────────────────────
# Each tab runs on its own, so an error in one tab never blanks the others.
def _run_tab(render, *args):
    try:
        render(*args)
    except Exception as e:
        st.error(f"This tab hit an error: {e}")
        st.caption("If it is an SSL/connection error, click Refresh data in the sidebar "
                   "(calls are retried up to 3 times).")
        with st.expander("Details"):
            import traceback; st.code(traceback.format_exc())

# Clarity + Bing history: saved to the Google Sheet in a background thread when due
# (Clarity forgets anything older than 3 days). Never blocks or breaks the page.
try:
    from collector import run_in_background_if_due
    run_in_background_if_due()
except Exception:
    pass

# Only the open tab is computed (tabs report .open when on_change is set), so a page load
# fetches what one tab needs instead of all nine.
TABS = [
    ("📈 Overview", "tabs.overview", True), ("🔎 Search Performance", "tabs.search_performance", True),
    ("🤖 AI Search", "tabs.ai_search", True), ("📄 Pages", "tabs.pages", True),
    ("🧭 Keyword Deep Dive", "tabs.keywords", False), ("💡 Opportunities", "tabs.opportunities", True),
    ("🅱 Bing", "tabs.bing", True), ("🖱 UX (Clarity)", "tabs.clarity", True), ("🧠 AI advice", "tabs.advisor", True),
]
_containers = st.tabs([t[0] for t in TABS], key="main_tab", on_change="rerun")
for (_label, _module, _with_controls), _tab in zip(TABS, _containers):
    if not _tab.open:
        continue
    with _tab:
        import importlib
        _render = importlib.import_module(_module).render
        if _with_controls:
            _run_tab(_render, dates, traffic, section_filter, controls)
        else:
            _run_tab(_render, dates, traffic, section_filter)

# ── Export All ────────────────────────────────────────────────────
st.divider()
st.subheader("⬇ Export all dashboard data")
st.caption("One Excel file with every table from every tab. Each sheet is labeled so an AI or analyst "
           "can read it without confusion. No data shown on screen is left out.")
if st.button("📥 Generate full export", width='stretch'):
    from export import multi_sheet_excel
    with st.spinner("Collecting all data..."):
        sheets = {}
        try:
            from data.ga4 import (fetch_daily_traffic, fetch_page_traffic, fetch_country_traffic,
                                  fetch_section_daily_ga4, fetch_mainsite_daily_ga4)
            from data.gsc import (fetch_gsc_daily_totals, fetch_gsc_page_summary,
                                  fetch_gsc_query_totals, fetch_gsc_device_totals,
                                  fetch_section_daily_gsc)
            from data.processing import join_ga4_gsc, classify_section
            cs,ce = dates["curr_start"], dates["curr_end"]
            ps,pe = dates["prev_start"], dates["prev_end"]

            # Sheet 1: Daily organic traffic
            d1 = fetch_daily_traffic(cs,ce,True)
            if not d1.empty: sheets["Daily Organic Users"] = d1

            # Sheet 2: Daily total traffic
            d1t = fetch_daily_traffic(cs,ce,False)
            if not d1t.empty: sheets["Daily Total Users"] = d1t

            # Sheet 2b: Daily users for exactly the channels picked in the sidebar
            if traffic != ("Organic Search",):
                d1s = fetch_daily_traffic(cs,ce,traffic)
                if not d1s.empty: sheets["Daily Users (sel channels)"] = d1s

            # Sheet 3: Daily GSC totals
            d2 = fetch_gsc_daily_totals(cs,ce)
            if not d2.empty: sheets["Daily GSC Totals"] = d2

            # Sheet 4: Page performance with changes (pages that fell to 0 are kept)
            from data.processing import compare_page_traffic
            from data.conferences import add_event_label
            pc = fetch_page_traffic(cs,ce,traffic)
            gsc_pc = fetch_gsc_page_summary(cs,ce)
            if not pc.empty:
                pp = fetch_page_traffic(ps,pe,traffic) if show_comparison else pd.DataFrame()
                joined = add_event_label(join_ga4_gsc(compare_page_traffic(pc, pp), gsc_pc), col="event")
                sheets["Page Performance"] = joined.sort_values(
                    "users_change" if "users_change" in joined.columns else "users_current", ascending=True)

            # Sheet 5: Section summary
            # Note: users per section is a sum of per-page users within that section.
            # A user visiting 3 pages in TCN counts 3 times in TCN's total. This is how
            # GA4's page-path dimension works (each page row is independently deduped).
            # The section sums will add up to MORE than the true site-wide dedup total.
            if not pc.empty:
                sec = pc.groupby("section", as_index=False).agg(
                    users=("totalUsers","sum"), sessions=("sessions","sum"), pages=("page_path","count"))
                total_u = sec["users"].sum()
                sec["user_share_pct"] = (sec["users"]/total_u*100).round(1) if total_u else 0
                sec["note"] = "Users = sum of per-page users (a multi-page visitor counts once per page)"
                sheets["Section Summary"] = sec.sort_values("users", ascending=False)

            # Sheet 6: Section daily trends (GA4)
            from config import SECTIONS
            sec_rows = []
            for s in SECTIONS:
                sd = fetch_section_daily_ga4(cs,ce,s["prefix"],traffic)
                if not sd.empty:
                    sd = sd.copy()
                    sd["section"] = s["name"]
                    sec_rows.append(sd)
            ms = fetch_mainsite_daily_ga4(cs,ce,traffic)
            if not ms.empty:
                ms = ms.copy()
                ms["section"] = "Main Site"
                sec_rows.append(ms)
            if sec_rows:
                sheets["Section Daily GA4"] = pd.concat(sec_rows, ignore_index=True)

            # Sheet 7: Section daily trends (GSC)
            gsc_sec_rows = []
            for s in SECTIONS:
                gsd = fetch_section_daily_gsc(cs,ce,s["gsc_pattern"])
                if not gsd.empty:
                    gsd = gsd.copy()
                    gsd["section"] = s["name"]
                    gsc_sec_rows.append(gsd)
            if gsc_sec_rows:
                sheets["Section Daily GSC"] = pd.concat(gsc_sec_rows, ignore_index=True)

            # Sheet 8: GSC queries
            q = fetch_gsc_query_totals(cs,ce)
            if not q.empty: sheets["GSC Queries (top 5K)"] = q.head(5000)

            # Sheet 9: Device
            dev = fetch_gsc_device_totals(cs,ce)
            if not dev.empty:
                total_cl = dev["clicks"].sum()
                dev["click_share_pct"] = (dev["clicks"]/total_cl*100).round(1) if total_cl else 0
                sheets["Device Split"] = dev

            # Sheet 10: Country
            ctr = fetch_country_traffic(cs,ce,traffic)
            if not ctr.empty:
                total_cu = ctr["totalUsers"].sum()
                ctr["user_share_pct"] = (ctr["totalUsers"]/total_cu*100).round(1) if total_cu else 0
                sheets["Country Traffic"] = ctr

            # Sheet: Traffic by channel (respects dates, comparison and sections)
            from data.ga4 import fetch_channel_breakdown
            from tabs.channels import build_channel_table
            chc = fetch_channel_breakdown(cs, ce, tuple(section_filter))
            if not chc.empty:
                chp = fetch_channel_breakdown(ps, pe, tuple(section_filter)) if show_comparison else None
                sheets["Channel Breakdown"] = build_channel_table(chc, chp, selected_channels)

            # Sheets: Google AI answers (AI Overviews + AI Mode), from 18 May 2026 only
            from data.ai import ai_window, comparable_previous, build_daily, page_table
            from data.gsc import fetch_gsc_ai_daily, fetch_gsc_ai_page_summary
            win = ai_window(cs, ce)
            if win:
                a_s, a_e, a_clamped = win
                ai_daily = build_daily(fetch_gsc_daily_totals(a_s, a_e), fetch_gsc_ai_daily(a_s, a_e))
                if not ai_daily.empty:
                    sheets["AI vs Regular Daily"] = ai_daily
                cmp_ok = show_comparison and not a_clamped and comparable_previous(ps, pe)
                ai_pages = page_table(fetch_gsc_page_summary(a_s, a_e), fetch_gsc_ai_page_summary(a_s, a_e),
                                      fetch_gsc_page_summary(ps, pe) if cmp_ok else None,
                                      fetch_gsc_ai_page_summary(ps, pe) if cmp_ok else None)
                if not ai_pages.empty:
                    keep = (ai_pages["ai_impressions"] > 0) | (ai_pages["flags"] != "")
                    if "ai_clicks_prev" in ai_pages.columns:
                        keep |= ai_pages["ai_clicks_prev"] > 0
                    sheets["AI Pages"] = ai_pages[keep]

            # Sheet: competing pages (always the last 13 full weeks, not the sidebar dates)
            try:
                from data.competing import fetch_competing_pages, for_display, table as _competing_table, window
                _w = window()
                _cp_pairs, _ = for_display(fetch_competing_pages(*_w), section_filter)
                if not _cp_pairs.empty:
                    sheets["Competing Pages"] = _competing_table(_cp_pairs).assign(Period=f"{_w[0]} to {_w[1]}")
            except Exception as ex_p:
                st.caption(f"Competing pages sheet skipped: {ex_p}")

            # Sheets: Bing (daily site totals + weekly pages in range)
            try:
                from data import bing as _bing
                if _bing.configured():
                    bd = _bing.load("daily")
                    bd = bd[(bd["date"] >= pd.Timestamp(cs)) & (bd["date"] <= pd.Timestamp(ce))]
                    if not bd.empty: sheets["Bing Daily"] = bd
                    bp = _bing.load("pages")
                    bp = bp[(bp["week_end"] >= pd.Timestamp(cs)) & (bp["week_end"] <= pd.Timestamp(ce))]
                    if not bp.empty: sheets["Bing Pages Weekly"] = bp
            except Exception as ex_b:
                st.caption(f"Bing sheets skipped: {ex_b}")

            # Sheet: Clarity template x device rows for collections in range
            try:
                from tabs.clarity import _load_all, _pick_runs, _rows
                _cl = _load_all()
                _cr = _pick_runs(_cl["clarity_runs"], cs, ce)
                if not _cr.empty:
                    _ct = _rows(_cl["clarity_template_device"], _cr["run_id"])
                    if not _ct.empty: sheets["Clarity Templates x Device"] = _ct
            except Exception as ex_c:
                st.caption(f"Clarity sheet skipped: {ex_c}")

            # Sheet 11: Previous period page data (for AI comparison)
            if show_comparison:
                pp2 = fetch_page_traffic(ps,pe,traffic)
                if not pp2.empty:
                    sheets["Prev Period Pages"] = pp2

            # Sheet 12: Previous period GSC queries
            if show_comparison:
                qp = fetch_gsc_query_totals(ps,pe)
                if not qp.empty: sheets["Prev Period Queries"] = qp.head(5000)

        except Exception as ex:
            st.error(f"Export error: {ex}")

        if sheets:
            meta = f"Binaytara SEO Monitor | {cs} to {ce} vs {ps} to {pe} | Generated {date.today()} | Channels: {traffic_label}"
            xlsx = multi_sheet_excel(sheets, meta)
            st.download_button("⬇ Download full export (.xlsx)", data=xlsx,
                               file_name=f"binaytara_seo_full_export_{cs}_to_{ce}.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               width='stretch')
            st.caption(f"Contains {len(sheets)} sheets: {', '.join(sheets.keys())}")
        else:
            st.warning("No data to export.")
