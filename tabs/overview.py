"""
Binaytara SEO Monitor v3 — Tab: Overview
Plain-English summary, scorecards, traffic by channel, trends, what moved (with
decline drill-down), and collapsible section and country breakdowns.
"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from config import (BRAND_NAVY, BRAND_GREEN, BRAND_RED, BRAND_GRAY,
                    SECTION_COLORS, SECTIONS, ROLLING_WINDOW_DAYS, SITE_DOMAIN,
                    DATA_LAG_DAYS)
from data.processing import (
    join_ga4_gsc, rolling_total, resample_timeseries, apply_smoothing, compare_page_traffic,
)
from data.conferences import add_event_label, ENDED
from export import to_excel_bytes, make_filename
from utils import fmt_range, touches_gsc_issue

def _nz(s): return pd.to_numeric(s, errors="coerce").fillna(0)
def _wmean(df, col, w):
    t = df[w].sum(); return (df[col]*df[w]).sum()/t if t else None
def _pct(c,p):
    if not p: return None
    return (c-p)/p*100
def _change_style(v):
    if isinstance(v, (int, float)) and not pd.isna(v):
        if v > 0: return f"color:{BRAND_GREEN};font-weight:600"
        if v < 0: return f"color:{BRAND_RED};font-weight:600"
    return ""

def _how(text):
    """Method notes live in a collapsed panel so they don't push the charts down."""
    with st.expander("ℹ️ How this is calculated"):
        st.markdown(text)

def _updown(c, p, unit=""):
    """'up 8% (+120)' / 'down 3% (−40)' / 'unchanged'."""
    if p is None:
        return ""
    d = c - p
    if d == 0:
        return "unchanged"
    pct = _pct(c, p)
    word = "up" if d > 0 else "down"
    pct_s = f"{abs(pct):.0f}% " if pct is not None else ""
    return f"{word} {pct_s}({d:+,}{unit})"


def render(dates, traffic, section_filter, controls=None):
    from data.ga4 import (fetch_daily_traffic, fetch_page_traffic, fetch_section_daily_ga4,
                          fetch_mainsite_daily_ga4, fetch_country_traffic, fetch_users_total_channels)
    from data.gsc import (fetch_gsc_daily_totals, fetch_gsc_page_summary,
                          fetch_section_daily_gsc, fetch_gsc_queries_for_page)

    controls = controls or {}
    gran = controls.get("granularity", "Daily")
    smooth = controls.get("smoothing", "Raw")
    label = controls.get("traffic_label", "Organic Search")
    sections = tuple(section_filter or ["All Sections"])
    all_sections = "All Sections" in sections

    cs, ce = dates["curr_start"], dates["curr_end"]
    ps, pe = dates["prev_start"], dates["prev_end"]
    show_cmp = dates.get("show_comparison", True)
    prev_range = fmt_range(ps, pe)

    summary_box = st.container()   # filled in at the end, once every number is known

    with st.spinner("Loading overview..."):
        gsc_daily = fetch_gsc_daily_totals(cs, ce)
        ga_daily = fetch_daily_traffic(cs, ce, traffic)
        pages_c = fetch_page_traffic(cs, ce, traffic)
        gsc_pages_c = fetch_gsc_page_summary(cs, ce)
        if show_cmp:
            pages_p = fetch_page_traffic(ps, pe, traffic)
            gsc_pages_p = fetch_gsc_page_summary(ps, pe)
        else:
            pages_p, gsc_pages_p = pd.DataFrame(), pd.DataFrame()

    if ga_daily.empty and gsc_daily.empty:
        st.warning("No data for this range. Check GA4/GSC access and dates.")
        return

    def _in_scope(df):
        return df if all_sections or df.empty else df[df["section"].isin(sections)]

    # ── Scorecards ────────────────────────────────────────────────
    # GA4 users: GA4's own deduplicated total for the exact range, channels and sections.
    # GSC clicks/impressions: summed from page-level data (clicks are additive).
    joined_c = join_ga4_gsc(pages_c[["page_path","section","totalUsers","sessions"]].rename(
        columns={"totalUsers":"users"}), gsc_pages_c)
    sc_c = _in_scope(joined_c)
    cur = {
        "users": fetch_users_total_channels(cs, ce, traffic, sections),
        "clicks": int(_nz(sc_c.get("gsc_clicks", pd.Series(dtype=float))).sum()),
        "impr": int(_nz(sc_c.get("gsc_impressions", pd.Series(dtype=float))).sum()),
    }
    cur["ctr"] = (cur["clicks"]/cur["impr"]) if cur["impr"] else 0
    cur["pos"] = _wmean(sc_c.assign(_i=_nz(sc_c.get("gsc_impressions",0)),
                                    _p=_nz(sc_c.get("gsc_position",0))), "_p", "_i")

    prev = None
    joined_p = pd.DataFrame()
    if show_cmp and not pages_p.empty:
        joined_p = join_ga4_gsc(pages_p[["page_path","section","totalUsers","sessions"]].rename(
            columns={"totalUsers":"users"}), gsc_pages_p)
        sc_p = _in_scope(joined_p)
        prev = {
            "users": fetch_users_total_channels(ps, pe, traffic, sections),
            "clicks": int(_nz(sc_p.get("gsc_clicks", pd.Series(dtype=float))).sum()),
            "impr": int(_nz(sc_p.get("gsc_impressions", pd.Series(dtype=float))).sum()),
        }
        prev["ctr"] = (prev["clicks"]/prev["impr"]) if prev["impr"] else 0
        prev["pos"] = _wmean(sc_p.assign(_i=_nz(sc_p.get("gsc_impressions",0)),
                                         _p=_nz(sc_p.get("gsc_position",0))), "_p", "_i")

    st.markdown("**Headline numbers**" + ("" if all_sections else f" · sections: {', '.join(sections)}"))
    c1,c2,c3,c4,c5 = st.columns(5)
    def _d(cur_v, prev_v):
        if not show_cmp or prev is None or prev_v in (None,0): return None, None
        return cur_v-prev_v, _pct(cur_v, prev_v)
    with c1:
        d,p = _d(cur["users"], prev["users"] if prev else None)
        st.metric(f"Users ({label})", f"{cur['users']:,}",
                  delta=f"{d:+,} ({p:+.0f}%)" if d is not None else None,
                  help="GA4 unique users for the exact dates, channels and sections chosen.")
    with c2:
        d,p = _d(cur["clicks"], prev["clicks"] if prev else None)
        st.metric("Clicks (Google)", f"{cur['clicks']:,}",
                  delta=f"{d:+,} ({p:+.0f}%)" if d is not None else None)
    with c3:
        d,p = _d(cur["impr"], prev["impr"] if prev else None)
        st.metric("Impressions (Google)", f"{cur['impr']:,}",
                  delta=f"{d:+,} ({p:+.0f}%)" if d is not None else None)
    with c4:
        if prev and show_cmp:
            dctr = (cur["ctr"]-prev["ctr"])*100
            st.metric("CTR", f"{cur['ctr']*100:.2f}%", delta=f"{dctr:+.2f} pts")
        else: st.metric("CTR", f"{cur['ctr']*100:.2f}%")
    with c5:
        if cur["pos"] is not None:
            if prev and show_cmp and prev["pos"] is not None:
                dp = cur["pos"]-prev["pos"]
                st.metric("Avg position", f"{cur['pos']:.1f}", delta=f"{dp:+.1f}", delta_color="inverse",
                          help="Lower is better, so a fall shows in green.")
            else: st.metric("Avg position", f"{cur['pos']:.1f}")
        else: st.metric("Avg position", "—")
    st.caption(f"Users = GA4, {label}. Clicks, impressions, CTR and position = Google Search Console "
               "(Google only). Recent partial days are excluded.")
    st.divider()

    # ── Traffic by channel ──────────────────────────────────────────
    from tabs.channels import render_channel_breakdown
    render_channel_breakdown(dates, section_filter, controls)
    st.divider()

    # ── Hero: rolling 28-day total ────────────────────────────────
    st.subheader("Monthly-scale trend (rolling 28-day total)")
    if not all_sections:
        st.caption("Trend charts are site-wide; the section filter applies to the numbers above and the tables below.")
    hero = go.Figure()
    if not gsc_daily.empty:
        hero.add_trace(go.Scatter(x=gsc_daily["date"],
            y=rolling_total(gsc_daily["clicks"], ROLLING_WINDOW_DAYS),
            mode="lines", name="Google clicks (GSC)", line=dict(color=BRAND_NAVY, width=2.5)))
    if not ga_daily.empty:
        hero.add_trace(go.Scatter(x=ga_daily["date"],
            y=rolling_total(ga_daily["totalUsers"], ROLLING_WINDOW_DAYS),
            mode="lines", name=f"Users ({label})", line=dict(color=BRAND_GREEN, width=2.5)))
    hero.update_layout(height=380, hovermode="x unified",
        legend=dict(orientation="h", y=1.02, x=1, xanchor="right"),
        margin=dict(l=40,r=50,t=20,b=30), yaxis=dict(title="28-day total"))
    st.plotly_chart(hero, width='stretch')
    st.caption("Read this as a trend line (up, down or flat). Starts 27 days after the range start.")
    _how("Each point is the sum of the previous 28 daily values. For clicks that is exact. For users "
         "it runs higher than a true 28-day unique count, because someone visiting on several days is "
         "counted once per day. For exact user totals use the headline numbers or the all-time history, "
         "which ask GA4 for a deduplicated count.")
    st.divider()

    # ── Exact trend ───────────────────────────────────────────────
    st.subheader(f"Exact trend — {gran.lower()}")
    exact = go.Figure()
    if not gsc_daily.empty:
        rs = resample_timeseries(gsc_daily, "date", gran, ["clicks","impressions"])
        y = apply_smoothing(rs["clicks"], smooth) if gran=="Daily" else rs["clicks"]
        exact.add_trace(go.Scatter(x=rs["date"], y=y, name="Google clicks (GSC)", line=dict(color=BRAND_NAVY, width=2)))
    if not ga_daily.empty:
        rs2 = resample_timeseries(ga_daily.rename(columns={"totalUsers":"users"}), "date", gran, ["users"])
        y2 = apply_smoothing(rs2["users"], smooth) if gran=="Daily" else rs2["users"]
        exact.add_trace(go.Scatter(x=rs2["date"], y=y2, name=f"Users ({label})", line=dict(color=BRAND_GREEN, width=2)))
    exact.update_layout(height=320, hovermode="x unified",
        legend=dict(orientation="h", y=1.02, x=1, xanchor="right"),
        margin=dict(l=40,r=20,t=20,b=30), yaxis_title="Count")
    st.plotly_chart(exact, width='stretch')

    # ── All-time history (collapsed) ────────────────────────────────
    with st.expander("📊 **All-time traffic history** (longest available real data)", expanded=False):
        from datetime import date as _date, timedelta as _td
        from data.ga4 import fetch_monthly_traffic_ga4
        hist_end = str(_date.today() - _td(days=DATA_LAG_DAYS))
        hist_start_ga = "2020-01-01"  # GA4 returns empty for dates before property existed
        hist_start_gsc = str(_date.today() - _td(days=480))  # ~16 months
        with st.spinner("Loading all-time history (GA4 + GSC)..."):
            monthly_ga = fetch_monthly_traffic_ga4(hist_start_ga, hist_end, traffic)
            hist_gsc = fetch_gsc_daily_totals(hist_start_gsc, hist_end)
        hist_fig = go.Figure()
        if not monthly_ga.empty:
            hist_fig.add_trace(go.Bar(x=monthly_ga["date"], y=monthly_ga["totalUsers"],
                name=f"GA4 users, {label} (monthly, deduplicated)", marker_color=BRAND_GREEN, opacity=0.7))
        if not hist_gsc.empty:
            monthly_gsc = hist_gsc.set_index("date").resample("MS")["clicks"].sum().reset_index()
            hist_fig.add_trace(go.Bar(x=monthly_gsc["date"], y=monthly_gsc["clicks"],
                name="Google clicks (monthly, summed)", marker_color=BRAND_NAVY, opacity=0.7))
        hist_fig.update_layout(barmode="group", height=350, hovermode="x unified",
            legend=dict(orientation="h", y=1.02, x=1, xanchor="right"),
            margin=dict(l=40,r=20,t=20,b=30), yaxis_title="Monthly total")
        st.plotly_chart(hist_fig, width='stretch')
        st.caption("Real data, not estimates. GA4 bars = GA4's own unique-user count for each calendar "
                   "month (matches GA4 Explore), going back to when the property was created. Click bars "
                   "= daily Google clicks summed per month; Search Console keeps only ~16 months.")
    st.divider()

    # ── What moved: FULL page list + drill-down ─────────────────────
    movers = pd.DataFrame()
    if show_cmp and not pages_p.empty:
        st.subheader("What moved: all pages that changed")
        movers = compare_page_traffic(pages_c, pages_p)
        movers = add_event_label(_in_scope(movers))
        movers = movers.rename(columns={"users_current":"users_c","users_previous":"users_p",
                                        "users_change":"change","users_pct_change":"pct_change"})

        # Summary badges
        growing = movers[movers["change"]>0]
        declining = movers[movers["change"]<0]
        stable = movers[movers["change"]==0]
        s1,s2,s3 = st.columns(3)
        with s1: st.metric("📈 Growing pages", f"{len(growing):,}", delta=f"+{int(growing['change'].sum()):,} users total")
        with s2: st.metric("📉 Declining pages", f"{len(declining):,}", delta=f"{int(declining['change'].sum()):,} users total")
        with s3: st.metric("→ Stable pages", f"{len(stable):,}")

        mover_sort = st.radio("Sort movers by", ["Biggest growth first","Biggest decline first","Biggest absolute change"],
                              index=0, horizontal=True, key="mover_sort")
        if mover_sort == "Biggest growth first":
            movers_sorted = movers.sort_values("change", ascending=False)
        elif mover_sort == "Biggest decline first":
            movers_sorted = movers.sort_values("change", ascending=True)
        else:
            movers_sorted = movers.assign(_abs=movers["change"].abs()).sort_values("_abs", ascending=False).drop(columns=["_abs"])

        show_stable = st.checkbox("Include pages with no change", value=False, key="show_stable")
        if not show_stable:
            movers_sorted = movers_sorted[movers_sorted["change"] != 0]

        cols = {"page_path":"Page","section":"Section","Event":"Event","users_c":"Current",
                "users_p":"Previous","change":"Change","pct_change":"% Change"}
        disp_movers = movers_sorted[list(cols)].rename(columns=cols).head(200)
        fmts = {"% Change": lambda v: f"{v:+.0f}%" if pd.notna(v) else "new"}
        sty = disp_movers.style.format(fmts).map(_change_style, subset=["Change","% Change"])
        st.dataframe(sty, width='stretch', hide_index=True, height=400)
        st.caption(f"Showing {len(disp_movers):,} of {len(movers_sorted):,} pages (export for all). "
                   "Event = conference pages: a drop on an **Ended event** page is expected after the event.")

        movers_xlsx = to_excel_bytes(movers_sorted.rename(columns=cols), "All Movers",
                                     f"Binaytara SEO Monitor | {cs} to {ce} vs {ps} to {pe}")
        st.download_button("⬇ Export all movers", data=movers_xlsx,
                           file_name=make_filename("all_movers", cs, ce),
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

        # Decline drill-down (ended events left out: their drop is expected)
        decliners = movers[(movers["change"]<0) & (movers["Event"] != ENDED)].sort_values("change")
        if not decliners.empty:
            st.markdown("---")
            st.markdown("**🔍 Drill into a declining page: see which queries lost clicks**")
            st.caption("Pick a declining page; its Google queries load on demand. Ended conferences are not listed.")
            change_of = dict(zip(decliners["page_path"], decliners["change"]))
            selected = st.selectbox("Declining page", decliners["page_path"].tolist(), key="decline_drilldown",
                                    format_func=lambda p: f"{p[:60]} ({int(change_of[p]):+,} users)")
            if selected:
                full_url = SITE_DOMAIN + selected
                with st.spinner(f"Loading queries for {selected[:50]}..."):
                    q_curr = fetch_gsc_queries_for_page(full_url, cs, ce)
                    q_prev = fetch_gsc_queries_for_page(full_url, ps, pe)
                if q_curr.empty and q_prev.empty:
                    st.info("No query data returned for this page. GSC may anonymize low-volume queries.")
                else:
                    cm = {r["query"]:r for _,r in q_curr.iterrows()} if not q_curr.empty else {}
                    pm = {r["query"]:r for _,r in q_prev.iterrows()} if not q_prev.empty else {}
                    rows = []
                    for q in set(cm)|set(pm):
                        c,p = cm.get(q), pm.get(q)
                        cc = int(c["clicks"]) if c is not None else 0
                        pc_ = int(p["clicks"]) if p is not None else 0
                        ci = int(c["impressions"]) if c is not None else 0
                        pi_ = int(p["impressions"]) if p is not None else 0
                        cp = round(c["position"],1) if c is not None else None
                        pp_ = round(p["position"],1) if p is not None else None
                        status = "New" if p is None else ("Lost" if c is None else "Retained")
                        rows.append({"Query":q,"Status":status,"Clicks now":cc,"Clicks prev":pc_,
                                     "Click Δ":cc-pc_,"Impr now":ci,"Impr prev":pi_,"Impr Δ":ci-pi_,
                                     "Pos now":cp,"Pos prev":pp_})
                    # Ties are broken by impressions change, then query text, so the same data
                    # always shows the same rows (set order is random between app restarts).
                    qdf = pd.DataFrame(rows)
                    lost = qdf[qdf["Click Δ"]<0].sort_values(["Click Δ","Impr Δ","Query"],
                                                             ascending=[True,True,True], kind="mergesort")
                    gained = qdf[qdf["Click Δ"]>0].sort_values(["Click Δ","Impr Δ","Query"],     # biggest gains first
                                                               ascending=[False,False,True], kind="mergesort")
                    if not lost.empty:
                        st.markdown(f"**Queries that lost clicks** ({len(lost)} queries, biggest 15 shown)")
                        st.dataframe(lost.head(15).style.map(_change_style, subset=["Click Δ","Impr Δ"]),
                                     width='stretch', hide_index=True)
                    if not gained.empty:
                        with st.expander(f"Queries that gained clicks ({len(gained)})"):
                            st.dataframe(gained.head(10), width='stretch', hide_index=True)
        st.divider()

    # ── Sections (collapsed) ────────────────────────────────────────
    with st.expander("🏷 **Sections**: trend over time and share of traffic", expanded=False):
        sec_metric = st.radio("Show", [f"Users ({label})", "Google clicks"], horizontal=True, key="sec_metric")
        sec_fig = go.Figure()
        for sec in SECTIONS:
            color = SECTION_COLORS.get(sec["name"], BRAND_GRAY)
            if sec_metric == "Google clicks":
                df = fetch_section_daily_gsc(cs, ce, sec["gsc_pattern"])
                if df.empty: continue
                rs = resample_timeseries(df, "date", gran, ["clicks"]); y = rs["clicks"]
            else:
                df = fetch_section_daily_ga4(cs, ce, sec["prefix"], traffic)
                if df.empty: continue
                rs = resample_timeseries(df.rename(columns={"totalUsers":"users"}), "date", gran, ["users"]); y = rs["users"]
            sec_fig.add_trace(go.Scatter(x=rs["date"], y=y, name=sec["name"], line=dict(color=color, width=2)))
        if sec_metric != "Google clicks":
            ms_ga = fetch_mainsite_daily_ga4(cs, ce, traffic)
            if not ms_ga.empty:
                rs3 = resample_timeseries(ms_ga.rename(columns={"totalUsers":"users"}), "date", gran, ["users"])
                sec_fig.add_trace(go.Scatter(x=rs3["date"], y=rs3["users"], name="Main Site",
                                             line=dict(color=SECTION_COLORS["Main Site"], width=2)))
        sec_fig.update_layout(height=400, hovermode="x unified",
            legend=dict(orientation="h", y=1.02, x=1, xanchor="right"),
            margin=dict(l=40,r=20,t=20,b=30), yaxis_title=sec_metric)
        st.plotly_chart(sec_fig, width='stretch')
        if sec_metric == "Google clicks":
            st.caption("Main Site is not shown for clicks: Search Console cannot filter 'everything except these paths'.")

        if not joined_c.empty:
            sec_t = joined_c.groupby("section", as_index=False).agg(
                Users=("users","sum"), Clicks=("gsc_clicks","sum"))
            total_u = sec_t["Users"].sum()
            sec_t["User share %"] = (sec_t["Users"]/total_u*100).round(1) if total_u else 0
            total_cl = sec_t["Clicks"].sum()
            sec_t["Click share %"] = (sec_t["Clicks"]/total_cl*100).round(1) if total_cl else 0
            if show_cmp and not joined_p.empty:
                sec_p = joined_p.groupby("section", as_index=False).agg(Prev_users=("users","sum"))
                sec_t = sec_t.merge(sec_p, on="section", how="left").fillna({"Prev_users":0})
                sec_t["Change"] = sec_t["Users"] - sec_t["Prev_users"]
                sec_t["% change"] = sec_t.apply(lambda r: _pct(r["Users"], r["Prev_users"]), axis=1)
            sec_t = sec_t.sort_values("Users", ascending=False).rename(columns={"section":"Section","Prev_users":"Prev users"})
            st.dataframe(sec_t.style.format({
                "User share %": "{:.1f}%", "Click share %": "{:.1f}%",
                "% change": lambda v: f"{v:+.0f}%" if pd.notna(v) else "—"
            }).map(_change_style, subset=[c for c in ["Change","% change"] if c in sec_t.columns]),
                width='stretch', hide_index=True)
            st.caption("Section users are a sum of per-page users, so a visitor who viewed several pages "
                       "counts once per page and the sections add up to more than the headline number. "
                       "To verify in GA4 Explore: Rows = Page path, Values = Total users, filter the channel "
                       "and 'Page path begins with /cancernews' (etc.), then sum the users column.")
            xlsx = to_excel_bytes(sec_t, "Section Split", f"Binaytara SEO Monitor | {cs} to {ce}")
            st.download_button("⬇ Export section split", data=xlsx,
                               file_name=make_filename("section_split", cs, ce),
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # ── Geography (collapsed) ───────────────────────────────────────
    with st.expander("🌍 **By country** (GA4)", expanded=False):
        with st.spinner("Loading country data..."):
            ctr_c = fetch_country_traffic(cs, ce, traffic)
            ctr_p = fetch_country_traffic(ps, pe, traffic) if show_cmp else pd.DataFrame()
        if ctr_c.empty:
            st.info("No country data.")
        else:
            ct = ctr_c.rename(columns={"totalUsers":"Users","country":"Country"})[["Country","Users"]]
            total = ct["Users"].sum()
            ct["Share %"] = (ct["Users"]/total*100).round(1) if total else 0
            if show_cmp and not ctr_p.empty:
                cp = ctr_p.rename(columns={"totalUsers":"Prev users","country":"Country"})[["Country","Prev users"]]
                ct = ct.merge(cp, on="Country", how="left").fillna({"Prev users":0})
                ct["Change"] = ct["Users"] - ct["Prev users"]
                ct["% change"] = ct.apply(lambda r: _pct(r["Users"], r["Prev users"]), axis=1)
            ct = ct.sort_values("Users", ascending=False)
            gl,gr = st.columns([2,3])
            with gl:
                fig = px.bar(ct.head(10).sort_values("Users"), x="Users", y="Country", orientation="h",
                             color_discrete_sequence=[BRAND_NAVY])
                fig.update_layout(height=360, margin=dict(l=10,r=10,t=10,b=30))
                st.plotly_chart(fig, width='stretch')
            with gr:
                cols = [c for c in ["Country","Users","Share %","Prev users","Change","% change"] if c in ct.columns]
                fmts = {"Share %": "{:.1f}%"}
                if "% change" in cols: fmts["% change"] = lambda v: f"{v:+.0f}%" if pd.notna(v) else "—"
                sty = ct.head(15)[cols].style.format(fmts)
                if "Change" in cols:
                    sty = sty.map(_change_style, subset=[c for c in ["Change","% change"] if c in cols])
                st.dataframe(sty, width='stretch', hide_index=True)
                st.caption(f"Top 15 of {len(ct):,} countries shown (export for all).")
            xlsx = to_excel_bytes(ct, "Country", f"Binaytara SEO Monitor | {cs} to {ce}")
            st.download_button("⬇ Export country table", data=xlsx,
                               file_name=make_filename("country", cs, ce),
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # ── Plain-English summary (shown at the top of the tab) ─────────
    with summary_box:
        lines = []
        cmp_txt = f" vs {prev_range}" if prev else ""
        lines.append(f"**Users ({label}):** {cur['users']:,}"
                     + (f", {_updown(cur['users'], prev['users'])}{cmp_txt}" if prev else "") + ".")
        lines.append(f"**Google clicks:** {cur['clicks']:,}"
                     + (f", {_updown(cur['clicks'], prev['clicks'])}" if prev else "") + ".")
        if cur["pos"] is not None:
            pos_txt = f"**Average Google position:** {cur['pos']:.1f}"
            if prev and prev["pos"] is not None:
                diff = cur["pos"] - prev["pos"]
                pos_txt += (f" (was {prev['pos']:.1f}, " + ("better" if diff < 0 else "worse" if diff > 0 else "same") + ")")
            lines.append(pos_txt + ".")
        if not movers.empty:
            live = movers[movers["Event"] != ENDED]
            if not live.empty and live["change"].max() > 0:
                g = live.loc[live["change"].idxmax()]
                lines.append(f"**Biggest gain:** `{g['page_path']}` ({int(g['change']):+,} users).")
            if not live.empty and live["change"].min() < 0:
                l = live.loc[live["change"].idxmin()]
                lines.append(f"**Biggest drop:** `{l['page_path']}` ({int(l['change']):+,} users).")
            ended = movers[(movers["Event"] == ENDED) & (movers["change"] < 0)]
            if not ended.empty:
                lines.append(f"Ended conference pages lost {int(-ended['change'].sum()):,} users in total, "
                             f"which is expected after the events ({len(ended)} pages).")
        if prev and (touches_gsc_issue(cs, ce) or touches_gsc_issue(ps, pe)):
            lines.append("⚠️ Impressions and position changes are unreliable for these dates "
                         "(Search Console logging issue); clicks and users are fine.")
        with st.container(border=True):
            st.markdown("**Summary**")
            st.markdown("\n".join(f"- {x}" for x in lines))
