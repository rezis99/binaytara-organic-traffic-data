"""
Binaytara SEO Monitor — Tab: AI Search
How the site does in Google's AI answers (AI Overviews + AI Mode, combined), how that
compares with the regular Google results, and whether AI answers and organic traffic
move together. Data: Search Console API, scope "generativeAi" (from 18 May 2026).
"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from config import (AI_COLOR, REGULAR_COLOR, BRAND_GRAY, BRAND_GREEN, BRAND_RED, SECTIONS,
                    DEFAULT_SECTION, AI_DATA_START, CORR_MIN_WEEKS, AI_DEPENDENT_SHARE,
                    AI_DEPENDENT_MIN_CLICKS, AI_LOW_CTR, AI_LOW_CTR_MIN_IMPRESSIONS,
                    AI_NOT_CITED_MAX_POSITION, AI_NOT_CITED_MIN_IMPRESSIONS, AI_MOVE_MIN_CLICKS)
from data.ai import (ai_window, comparable_previous, build_daily, totals, contribution,
                     weekly_full, correlation_table, indexed, page_table, moving_pages,
                     section_summary, pearson)
from data.processing import resample_timeseries, apply_smoothing
from data.conferences import add_event_label
from export import to_excel_bytes, make_filename
from utils import fmt_range

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_ROWS = 500
GA4_COLOR = BRAND_GRAY   # context series, drawn dashed so it never relies on colour alone


def _how(text, title="ℹ️ How this is calculated"):
    with st.expander(title):
        st.markdown(text)


def _delta(c, p):
    if p is None:
        return None
    d = c - p
    return f"{d:+,.0f}" + (f" ({d / p * 100:+.0f}%)" if p else "")


def _pts(c, p, digits=1):
    if c is None or p is None:
        return None
    v = round((c - p) * 100, digits)
    return f"{v:+.{digits}f} pts" if v != 0 else f"{0:.{digits}f} pts"


def _pct_s(v, digits=1):
    return "—" if v is None or pd.isna(v) else f"{v * 100:.{digits}f}%"


def _scope(section_filter):
    """(page_pattern, ga4_prefix, label, note) for the daily charts.
    Search Console can filter AI data by 'page contains', so one named section can be
    charted on its own. Main Site or several sections fall back to the whole site."""
    named = [s for s in (section_filter or []) if s != "All Sections"]
    if not named or "All Sections" in (section_filter or []):
        return None, None, "whole site", None
    if len(named) == 1 and named[0] != DEFAULT_SECTION:
        sec = next(s for s in SECTIONS if s["name"] == named[0])
        return sec["gsc_pattern"], sec["prefix"], named[0], None
    return None, None, "whole site", ("The charts show the whole site: they can follow one section at a "
                                      "time (not Main Site). The section and page tables below follow "
                                      "your section choice.")


def _load_daily(s, e, pattern, prefix, traffic):
    from data.gsc import fetch_gsc_daily_totals, fetch_section_daily_gsc, fetch_gsc_ai_daily
    from data.ga4 import fetch_daily_traffic, fetch_section_daily_ga4
    overall = fetch_section_daily_gsc(s, e, pattern) if pattern else fetch_gsc_daily_totals(s, e)
    ai = fetch_gsc_ai_daily(s, e, pattern)
    daily = build_daily(overall, ai)
    ga = fetch_section_daily_ga4(s, e, prefix, traffic) if prefix else fetch_daily_traffic(s, e, traffic)
    if not ga.empty and not daily.empty:
        g = ga[["date", "totalUsers"]].rename(columns={"totalUsers": "ga_users"})
        daily = daily.merge(g, on="date", how="left")
    return daily


def _summary_sentence(cur, prev, contrib):
    share = cur["ai_click_share"]
    parts = [f"Google's AI answers brought **{cur['clicks_ai']:,.0f} clicks**, "
             f"**{_pct_s(share, 0)} of all Google clicks**"]
    if prev and prev["ai_click_share"] is not None and share is not None:
        diff = (share - prev["ai_click_share"]) * 100
        parts.append(f" ({'up' if diff >= 0 else 'down'} {abs(diff):.1f} points from {_pct_s(prev['ai_click_share'], 0)})")
    parts.append(". ")
    if cur["ctr_ai"] is not None and cur["ctr_regular"] is not None:
        better = cur["ctr_ai"] > cur["ctr_regular"]
        parts.append(f"When the site appears in an AI answer, **{_pct_s(cur['ctr_ai'], 2)}** of those views turn "
                     f"into a click, {'higher' if better else 'lower'} than **{_pct_s(cur['ctr_regular'], 2)}** "
                     "in the regular results. ")
    if contrib and contrib["total"] != 0:
        word = "rose" if contrib["total"] > 0 else "fell"
        parts.append(f"Google clicks {word} by {abs(contrib['total']):,.0f}: "
                     f"{contrib['ai']:+,.0f} from AI answers and {contrib['regular']:+,.0f} from regular results.")
    return "".join(parts)


def _relationship_sentence(corr):
    """One plain sentence from the week-to-week correlations."""
    def r_of(name):
        row = corr[corr["Compared"] == name]
        if row.empty:
            return None
        v = row["Week-to-week changes (r)"].iloc[0]
        return None if pd.isna(v) else float(v)
    r_ar = r_of("AI clicks ↔ Regular clicks")
    out = []
    if r_ar is not None:
        if r_ar <= -0.3:
            out.append(f"In weeks when AI clicks go up, regular clicks tend to go down (r {r_ar:+.2f}). "
                       "AI answers may be taking clicks that used to go to the regular results.")
        elif r_ar >= 0.3:
            out.append(f"AI clicks and regular clicks tend to rise and fall in the same weeks (r {r_ar:+.2f}), "
                       "so the same things (search demand, seasons, holidays) drive both. That doesn't rule out "
                       "a slow shift from regular results to AI answers: check whether the AI share line above "
                       "keeps rising and how the change below splits.")
        else:
            out.append(f"AI clicks and regular clicks mostly move independently (r {r_ar:+.2f}): a change in one "
                       "says little about the other, so watch both.")
    ga_lines = []
    for name, lbl in [("AI clicks ↔ GA4 users", "AI clicks"), ("Regular clicks ↔ GA4 users", "regular clicks")]:
        r = r_of(name)
        if r is not None:
            ga_lines.append((lbl, r))
    if ga_lines:
        txt = " and ".join(f"{lbl} (r {r:+.2f})" for lbl, r in ga_lines)
        out.append(f"Week to week, GA4 users follow {txt}.")
    return " ".join(out)


def render(dates, traffic, section_filter, controls=None):
    from data.gsc import (fetch_gsc_page_summary, fetch_gsc_ai_page_summary, fetch_gsc_ai_by,
                          fetch_gsc_device_totals, fetch_gsc_country_totals)

    controls = controls or {}
    gran = controls.get("granularity", "Daily")
    smooth = controls.get("smoothing", "Raw")
    label = controls.get("traffic_label", "Organic Search")

    st.caption("How binaytara.org does in **Google's AI answers** (AI Overviews and AI Mode, which Google "
               "reports together) and how that compares with the **regular Google results**. Source: "
               "Search Console. Google has this data from 18 May 2026 onward.")

    win = ai_window(dates["curr_start"], dates["curr_end"])
    if win is None:
        st.info(f"Google has AI-answer data from {fmt_range(AI_DATA_START, AI_DATA_START)} onward. "
                "Pick a date range that ends after that.")
        return
    cs, ce, clamped = win
    ps, pe = dates["prev_start"], dates["prev_end"]
    show_cmp = dates.get("show_comparison", True) and not clamped and comparable_previous(ps, pe)
    if clamped:
        st.info(f"This tab starts on {fmt_range(cs, cs)}, the first day Google has AI data, so it covers "
                f"{fmt_range(cs, ce)}. Comparisons are off because the two periods would not match.")
    elif dates.get("show_comparison", True) and not show_cmp:
        st.info("The comparison period starts before Google's AI data begins (18 May 2026), so this tab "
                "shows no comparison. Pick 'Previous period' with a shorter range to compare.")

    pattern, prefix, scope_label, scope_note = _scope(section_filter)
    if scope_note:
        st.info(scope_note)

    with st.spinner("Loading Google AI data..."):
        daily = _load_daily(cs, ce, pattern, prefix, traffic)
        daily_p = _load_daily(ps, pe, pattern, prefix, traffic) if show_cmp else pd.DataFrame()
    if daily.empty:
        st.warning("No Search Console data for this range.")
        return
    cur, prev = totals(daily), (totals(daily_p) if show_cmp else None)
    contrib = contribution(cur, prev)

    # ── 1. Headline ──────────────────────────────────────────
    st.subheader(f"Google AI answers at a glance ({scope_label})")
    st.markdown(_summary_sentence(cur, prev, contrib))
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Clicks from AI answers", f"{cur['clicks_ai']:,.0f}",
              delta=_delta(cur["clicks_ai"], prev["clicks_ai"]) if prev else None)
    m2.metric("Share of Google clicks from AI", _pct_s(cur["ai_click_share"]),
              delta=_pts(cur["ai_click_share"], prev["ai_click_share"]) if prev else None,
              help="AI-answer clicks ÷ all Google clicks (AI + regular results).")
    m3.metric("AI answer CTR", _pct_s(cur["ctr_ai"], 2),
              delta=_pts(cur["ctr_ai"], prev["ctr_ai"], 2) if prev else None,
              help=f"Clicks ÷ impressions inside AI answers. Regular results CTR: {_pct_s(cur['ctr_regular'], 2)}.")
    m4.metric("Times shown in AI answers", f"{cur['impr_ai']:,.0f}",
              delta=_delta(cur["impr_ai"], prev["impr_ai"]) if prev else None,
              help=f"Impressions. Share of all Google impressions: {_pct_s(cur['ai_impr_share'])}.")

    # ── 2. Trend ─────────────────────────────────────────────
    st.divider()
    st.subheader(f"AI answers vs regular results over time ({gran.lower()})")
    rs = resample_timeseries(daily, "date", gran, sum_cols=["clicks_ai", "clicks_regular", "clicks_all"])
    if gran == "Daily" and smooth != "Raw":
        for c in ["clicks_ai", "clicks_regular", "clicks_all"]:
            rs[c] = apply_smoothing(rs[c], smooth)
    rs["share"] = rs["clicks_ai"] / rs["clicks_all"].where(rs["clicks_all"] > 0) * 100
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.1, row_heights=[0.62, 0.38],
                        subplot_titles=("Google clicks: AI answers and regular results",
                                        "Share of Google clicks from AI answers (%)"))
    fig.add_trace(go.Scatter(x=rs["date"], y=rs["clicks_regular"], name="Regular results",
                             line=dict(color=REGULAR_COLOR, width=2),
                             hovertemplate="%{y:,.0f} clicks<extra>Regular results</extra>"), row=1, col=1)
    fig.add_trace(go.Scatter(x=rs["date"], y=rs["clicks_ai"], name="AI answers",
                             line=dict(color=AI_COLOR, width=2),
                             hovertemplate="%{y:,.0f} clicks<extra>AI answers</extra>"), row=1, col=1)
    fig.add_trace(go.Scatter(x=rs["date"], y=rs["share"], name="AI share of clicks", showlegend=False,
                             line=dict(color=AI_COLOR, width=2, dash="dot"),
                             hovertemplate="%{y:.1f}% of clicks<extra>AI share</extra>"), row=2, col=1)
    fig.update_yaxes(rangemode="tozero", row=1, col=1)
    fig.update_yaxes(rangemode="tozero", ticksuffix="%", row=2, col=1)
    fig.update_layout(height=520, hovermode="x unified", margin=dict(l=40, r=20, t=50, b=30),
                      legend=dict(orientation="h", y=1.1, x=1, xanchor="right"))
    st.plotly_chart(fig, width="stretch")
    st.caption("Regular results = all Google clicks minus AI-answer clicks."
               + (" Smoothed lines are trailing averages." if gran == "Daily" and smooth != "Raw" else ""))

    # ── 3. Relationship with organic traffic ─────────────────
    st.divider()
    st.subheader("Do AI answers and organic traffic move together?")
    cols = ["clicks_ai", "clicks_regular"] + (["ga_users"] if "ga_users" in daily.columns else [])
    weekly = weekly_full(daily, cols)
    if len(weekly) < CORR_MIN_WEEKS:
        st.info(f"This needs at least {CORR_MIN_WEEKS} full weeks (Monday to Sunday); this range has "
                f"{len(weekly)}. Pick 'Last 3 months' or longer.")
    else:
        idx = indexed(weekly, cols)
        fig2 = go.Figure()
        series = [("clicks_regular", "Regular-result clicks", REGULAR_COLOR, "solid"),
                  ("clicks_ai", "AI-answer clicks", AI_COLOR, "solid"),
                  ("ga_users", f"GA4 users ({label})", GA4_COLOR, "dash")]
        for c, name, color, dash in series:
            if c in idx.columns:
                fig2.add_trace(go.Scatter(
                    x=idx["week_start"], y=idx[c], name=name, line=dict(color=color, width=2, dash=dash),
                    customdata=weekly[c], hovertemplate="%{y:.0f} (actual %{customdata:,.0f})<extra>" + name + "</extra>"))
        fig2.add_hline(y=100, line=dict(color="#B8C0CC", width=1))
        fig2.update_layout(title="Weekly totals indexed to the first full week (= 100)", height=380,
                           hovermode="x unified", margin=dict(l=40, r=20, t=60, b=30),
                           legend=dict(orientation="h", y=1.12, x=1, xanchor="right"),
                           xaxis_title="Week starting", yaxis_title="Index (first week = 100)")
        st.plotly_chart(fig2, width="stretch")

        pairs = [("AI clicks", "clicks_ai", "Regular clicks", "clicks_regular")]
        if "ga_users" in weekly.columns:
            pairs += [("AI clicks", "clicks_ai", "GA4 users", "ga_users"),
                      ("Regular clicks", "clicks_regular", "GA4 users", "ga_users")]
        corr = correlation_table(weekly, pairs)
        st.markdown(_relationship_sentence(corr))
        st.dataframe(corr, width="stretch", hide_index=True, column_config={
            "Weekly totals (r)": st.column_config.NumberColumn(format="%+.2f"),
            "Week-to-week changes (r)": st.column_config.NumberColumn(format="%+.2f"),
            "What it means": st.column_config.TextColumn(width="large")})
        st.caption(f"Based on {len(weekly)} full weeks ({len(weekly) - 1} week-to-week changes), "
                   f"{scope_label}. GA4 users = {label}, daily counts added up per week.")
        _how("**r** (correlation) runs from −1 to +1. +1: the two always move up and down together; "
             "0: no link; −1: when one goes up the other goes down. Roughly, 0.6 or more is strong, "
             "0.3–0.6 moderate, below 0.3 weak.\n\n"
             "**Weekly totals** shows whether the two share a long-term trend; two series that both grow "
             "for unrelated reasons still score high, so read it with care. **Week-to-week changes** "
             "compares each week's % change and is the better test of whether they react to the same "
             "things.\n\n"
             "Only full Monday–Sunday weeks are used, so a half week at the edge isn't read as a drop. "
             "Correlation shows that two things move together, not that one causes the other. With "
             "about 12 weeks of data, a single holiday week can shift r noticeably.")

    # ── 4. What changed (decomposition) ──────────────────────
    if show_cmp and contrib:
        st.divider()
        st.subheader("Where the change in Google clicks came from")
        bars = pd.DataFrame({"part": ["AI answers", "Regular results", "All Google clicks"],
                             "change": [contrib["ai"], contrib["regular"], contrib["total"]],
                             "color": [AI_COLOR, REGULAR_COLOR, BRAND_GRAY]})
        fig3 = go.Figure(go.Bar(y=bars["part"], x=bars["change"], orientation="h", marker_color=bars["color"],
                                text=[f"{v:+,.0f}" for v in bars["change"]], textposition="outside",
                                hovertemplate="%{y}: %{x:+,.0f} clicks<extra></extra>"))
        fig3.add_vline(x=0, line=dict(color="#888", width=1))
        fig3.update_layout(height=220, margin=dict(l=10, r=40, t=10, b=30), xaxis_title="Change in clicks",
                           yaxis=dict(autorange="reversed"))
        st.plotly_chart(fig3, width="stretch")
        st.caption(f"{fmt_range(cs, ce)} compared with {fmt_range(ps, pe)}.")

    # ── 5. Pages (data shared by sections 5–7) ───────────────
    with st.spinner("Loading AI data per page..."):
        all_c = fetch_gsc_page_summary(cs, ce)
        ai_c = fetch_gsc_ai_page_summary(cs, ce)
        all_p = fetch_gsc_page_summary(ps, pe) if show_cmp else None
        ai_p = fetch_gsc_ai_page_summary(ps, pe) if show_cmp else None
    pages = page_table(all_c, ai_c, all_p, ai_p)
    if pages.empty:
        st.info("No page data from Search Console for this range.")
        return
    if section_filter and "All Sections" not in section_filter:
        pages = pages[pages["section"].isin(section_filter)]
    pages = add_event_label(pages, col="event")

    st.divider()
    st.subheader("By section")
    sec = section_summary(pages)
    if not sec.empty:
        sd = pd.DataFrame({
            "Section": sec["section"], "Google clicks": sec["gsc_clicks"], "AI clicks": sec["ai_clicks"],
            "% clicks from AI": sec["ai_click_share"] * 100, "AI CTR": sec["ai_ctr"] * 100,
            "Regular CTR": sec["regular_ctr"] * 100})
        if "ai_clicks_change" in sec.columns:
            sd["AI clicks change"] = sec["ai_clicks_change"]
            sd["Regular clicks change"] = sec["regular_clicks_change"]
        st.dataframe(sd, width="stretch", hide_index=True, column_config={
            "% clicks from AI": st.column_config.NumberColumn(format="%.1f%%"),
            "AI CTR": st.column_config.NumberColumn(format="%.2f%%"),
            "Regular CTR": st.column_config.NumberColumn(format="%.2f%%"),
            "Google clicks": st.column_config.NumberColumn(format="localized"),
            "AI clicks": st.column_config.NumberColumn(format="localized"),
            "AI clicks change": st.column_config.NumberColumn(format="%+.0f"),
            "Regular clicks change": st.column_config.NumberColumn(format="%+.0f")})
        st.caption("Sums of page rows. Section totals can differ slightly from the charts above, which use "
                   "Google's own daily totals.")

    st.divider()
    st.subheader("Pages in Google AI answers")
    views = {
        "All pages shown in AI answers": lambda d: d[d["ai_impressions"] > 0],
        f"AI-dependent: {AI_DEPENDENT_SHARE:.0%}+ of Google clicks from AI": lambda d: d[d["flags"].str.contains("AI-dependent")],
        f"Cited, rarely clicked: AI CTR under {AI_LOW_CTR:.1%}": lambda d: d[d["flags"].str.contains("Cited, rarely clicked")],
        f"Ranks (position ≤ {AI_NOT_CITED_MAX_POSITION}) but not in AI answers": lambda d: d[d["flags"].str.contains("Ranks, not cited")],
    }
    if "movement" in pages.columns:
        views["Moving: AI clicks up, regular clicks down"] = lambda d: d[(d["movement"] == "AI up, regular down")]
        views["Moving: AI clicks down"] = lambda d: d[d["ai_clicks_change"] < 0].sort_values("ai_clicks_change")
    view = st.selectbox("Show", list(views.keys()), index=0, key="ai_page_view")
    shown = views[view](pages)
    tbl = pd.DataFrame({
        "Page": shown["page_path"], "Section": shown["section"], "Event": shown["event"],
        "AI impressions": shown["ai_impressions"], "AI clicks": shown["ai_clicks"],
        "AI CTR": shown["ai_ctr"] * 100, "Regular clicks": shown["regular_clicks"],
        "Regular CTR": shown["regular_ctr"] * 100, "% clicks from AI": shown["ai_click_share"] * 100,
        "Avg position (all results)": shown["gsc_position"]})
    if "movement" in shown.columns:
        tbl["AI clicks change"] = shown["ai_clicks_change"]
        tbl["Regular clicks change"] = shown["regular_clicks_change"]
        tbl["Movement"] = shown["movement"]
    tbl["Flags"] = shown["flags"]
    st.dataframe(tbl.head(MAX_ROWS), width="stretch", hide_index=True, column_config={
        "Page": st.column_config.TextColumn(width="large"),
        "AI CTR": st.column_config.NumberColumn(format="%.2f%%"),
        "Regular CTR": st.column_config.NumberColumn(format="%.2f%%"),
        "% clicks from AI": st.column_config.NumberColumn(format="%.0f%%"),
        "Avg position (all results)": st.column_config.NumberColumn(format="%.1f"),
        "AI clicks change": st.column_config.NumberColumn(format="%+.0f"),
        "Regular clicks change": st.column_config.NumberColumn(format="%+.0f")})
    st.caption(f"Showing {min(len(tbl), MAX_ROWS):,} of {len(tbl):,} pages" +
               (" (export for all)" if len(tbl) > MAX_ROWS else "") + ".")
    _how(f"**AI-dependent:** at least {AI_DEPENDENT_MIN_CLICKS} Google clicks and {AI_DEPENDENT_SHARE:.0%} or "
         "more of them from AI answers. If Google stops citing the page, most of its search traffic goes. "
         "Keep these pages accurate and up to date.\n\n"
         f"**Cited, rarely clicked:** {AI_LOW_CTR_MIN_IMPRESSIONS:,}+ AI impressions with AI CTR under "
         f"{AI_LOW_CTR:.1%}. The AI answer already covers what the page says. Add what a summary can't "
         "give: original data, tables, expert views, tools, next steps, and a clearer title.\n\n"
         f"**Ranks but not in AI answers:** average position {AI_NOT_CITED_MAX_POSITION} or better with "
         f"{AI_NOT_CITED_MIN_IMPRESSIONS:,}+ impressions, but no AI impressions. Make it easy to quote: a "
         "direct answer near the top, clear headings, short factual paragraphs, author credentials, "
         "structured data.\n\n"
         "**Movement** compares AI and regular clicks with the comparison period. Average position is for "
         "all results; Google gives no position for AI answers.", "ℹ️ What the views and flags mean")
    meta = f"Binaytara SEO Monitor | AI answer pages | {cs} to {ce}" + (f" vs {ps} to {pe}" if show_cmp else "") + " | CTR in %"
    st.download_button("⬇ Export AI pages", data=to_excel_bytes(tbl, "AI Pages", meta),
                       file_name=make_filename("ai_pages", cs, ce), mime=XLSX)

    # ── 6. Page movement scatter ─────────────────────────────
    mv = moving_pages(pages)
    if show_cmp and not mv.empty:
        st.divider()
        st.subheader("How each page's AI and regular clicks moved")
        counts = mv["movement"].value_counts()
        order = ["Both up", "AI up, regular down", "AI down, regular up", "Both down", "No change in one of them"]
        cdf = pd.DataFrame({"Movement": order, "Pages": [int(counts.get(o, 0)) for o in order]})
        c1, c2 = st.columns([1, 2])
        with c1:
            st.dataframe(cdf, width="stretch", hide_index=True)
            r = pearson(mv["ai_clicks_change"], mv["regular_clicks_change"])
            r_rank = pearson(mv["ai_clicks_change"].rank(), mv["regular_clicks_change"].rank())
            if r_rank is not None:
                st.caption(f"{len(mv):,} pages with {AI_MOVE_MIN_CLICKS}+ Google clicks in either period. "
                           f"Rank correlation of the two changes: {r_rank:+.2f} (ordinary r {r:+.2f}, which a "
                           "few big pages can dominate).")
        with c2:
            fig4 = go.Figure(go.Scatter(
                x=mv["regular_clicks_change"], y=mv["ai_clicks_change"], mode="markers",
                marker=dict(size=9, color=AI_COLOR, opacity=0.65, line=dict(color="white", width=1)),
                customdata=mv[["page_path", "movement"]].values,
                hovertemplate="%{customdata[0]}<br>Regular clicks %{x:+,.0f}<br>AI clicks %{y:+,.0f}"
                              "<br>%{customdata[1]}<extra></extra>"))
            fig4.add_hline(y=0, line=dict(color="#888", width=1))
            fig4.add_vline(x=0, line=dict(color="#888", width=1))
            fig4.update_layout(height=380, margin=dict(l=40, r=20, t=30, b=40),
                               xaxis_title="Change in regular-result clicks",
                               yaxis_title="Change in AI-answer clicks")
            st.plotly_chart(fig4, width="stretch")
        st.caption("Top-left: AI answers gained while regular results lost; these may be clicks moving "
                   "from regular results into AI answers. Bottom-left: lost in both; check rankings and freshness.")

    # ── 7. Device and country ────────────────────────────────
    st.divider()
    st.subheader("By device and country (whole site)")
    d1, d2 = st.columns(2)
    for col, dim, all_fn in [(d1, "device", fetch_gsc_device_totals), (d2, "country", fetch_gsc_country_totals)]:
        with col:
            a = fetch_gsc_ai_by(cs, ce, dim)
            t = all_fn(cs, ce)
            if a.empty or t.empty:
                st.info(f"No {dim} data.")
                continue
            a = a.copy(); t = t.copy()
            if dim == "device":
                a["device"] = a["device"].str.title()
            m = a.merge(t[[dim, "clicks"]].rename(columns={"clicks": "all_clicks"}), on=dim, how="left")
            m["% clicks from AI"] = m["clicks"] / m["all_clicks"].where(m["all_clicks"] > 0) * 100
            m["AI CTR"] = m["clicks"] / m["impressions"].where(m["impressions"] > 0) * 100
            m = m.sort_values("clicks", ascending=False).head(10).rename(columns={
                dim: dim.title(), "clicks": "AI clicks", "impressions": "AI impressions"})
            if dim == "country":
                m["Country"] = m["Country"].str.upper()
            st.dataframe(m[[dim.title(), "AI clicks", "AI impressions", "AI CTR", "% clicks from AI"]],
                         width="stretch", hide_index=True, column_config={
                             "AI CTR": st.column_config.NumberColumn(format="%.2f%%"),
                             "% clicks from AI": st.column_config.NumberColumn(format="%.0f%%")})

    _how("**What Google gives:** clicks, impressions and CTR for AI Overviews and AI Mode together "
         "(Search Console API, scope `generativeAi`), by date, page, country and device, from 18 May 2026.\n\n"
         "**What it doesn't give:** search queries (Google keeps them private for AI answers), average "
         "position, or a split between AI Overviews and AI Mode. Search Console's Insights page has "
         "grouped AI queries and an 'impression share' range for some sites; that is not in the API.\n\n"
         "**Regular results** = all Google results minus AI answers. Google counts a site once per search "
         "even when it appears in both, so this split is a close estimate, not exact.",
         "ℹ️ About this data")
