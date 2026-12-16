"""
Binaytara SEO Monitor — Bing tab.

Bing Webmaster Tools data (live API + the Google Sheet history), grouped the same way
as the rest of the dashboard: by page template and section, next to Google numbers
for the same pages, so the question is always "where is Bing different from Google?".
"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go

from config import BRAND_NAVY, BRAND_GRAY, BRANDED_TERMS, REGULAR_COLOR
from data.processing import normalize_path, classify_section, classify_template, resample_timeseries
from data.conferences import add_event_label
from export import to_excel_bytes, make_filename
from utils import fmt_range

BING_COLOR = "#00809D"   # teal, distinct from Google blue (REGULAR_COLOR)
MIN_IMPR_STRIKING = 30


def _delta(c, p):
    if p is None or pd.isna(p):
        return None
    d = c - p
    return f"{d:+,.0f}" + (f" ({d / p * 100:+.0f}%)" if p else "")


def _in(df, col, s, e):
    return df[(df[col] >= pd.Timestamp(s)) & (df[col] <= pd.Timestamp(e))].copy()


def _weekly_group(pages, by):
    """Weighted totals of weekly page rows grouped by `by` (position weighted by impressions)."""
    if pages.empty:
        return pd.DataFrame(columns=by + ["clicks", "impressions", "ctr", "avg_position"])
    p = pages.copy()
    p["_w"] = p["avg_impression_position"] * p["impressions"]
    g = p.groupby(by, as_index=False).agg(clicks=("clicks", "sum"), impressions=("impressions", "sum"),
                                          _w=("_w", "sum"))
    g["ctr"] = (g["clicks"] / g["impressions"].where(g["impressions"] > 0) * 100).round(2)
    g["avg_position"] = (g["_w"] / g["impressions"].where(g["impressions"] > 0)).round(1)
    return g.drop(columns="_w")


def _ai_citations(cs, ce):
    """Bing's AI Performance report has no API: upload its CSV export here; rows are kept in the
    Google Sheet (tab bing_ai_citations) so the history grows with each upload."""
    from data import sheets
    st.caption("Bing Webmaster Tools → **AI Performance** → Download (CSV). It counts how often Copilot and "
               "Bing's AI answers cite binaytara.org. Bing has no API for it, so upload each new export here; "
               "rows are merged into the Google Sheet (duplicates are dropped).")
    up = st.file_uploader("Upload the AI Performance CSV", type=["csv"], key="bing_ai_csv")
    if up is not None and sheets.configured():
        try:
            new = pd.read_csv(up)
            new.columns = [str(c).strip() for c in new.columns]
            old = sheets.read_tab("bing_ai_citations")
            both = pd.concat([old.astype(str), new.astype(str)], ignore_index=True) if not old.empty else new.astype(str)
            both = both.drop_duplicates().reset_index(drop=True)
            sheets.replace_tab("bing_ai_citations", both)
            st.success(f"Saved: {len(new)} rows uploaded, {len(both)} rows in history.")
        except Exception as e:
            st.error(f"Could not read that file: {e}")
    if not sheets.configured():
        st.info("Needs data_sheet_id in Secrets.")
        return
    try:
        h = sheets.read_tab("bing_ai_citations")
    except Exception:
        h = pd.DataFrame()
    if h.empty:
        st.caption("No citation data uploaded yet.")
        return
    date_col = next((c for c in h.columns if "date" in c.lower() or "day" in c.lower()), None)
    num = [c for c in h.columns if c != date_col and pd.to_numeric(h[c], errors="coerce").notna().mean() > 0.8]
    for c in num:
        h[c] = pd.to_numeric(h[c], errors="coerce")
    if date_col:
        h[date_col] = pd.to_datetime(h[date_col], errors="coerce")
        cur = h[(h[date_col] >= pd.Timestamp(cs)) & (h[date_col] <= pd.Timestamp(ce))]
        if num and not cur.empty:
            fig = go.Figure()
            for c in num[:3]:
                s = cur.groupby(date_col)[c].sum().reset_index()
                fig.add_trace(go.Scatter(x=s[date_col], y=s[c], name=c))
            fig.update_layout(height=300, hovermode="x unified", margin=dict(l=40, r=20, t=20, b=30))
            st.plotly_chart(fig, width="stretch")
        st.dataframe(cur if not cur.empty else h.tail(200), hide_index=True, width="stretch")
    else:
        st.dataframe(h.tail(200), hide_index=True, width="stretch")


def _setup_help():
    st.info("Bing is not connected yet. Add these to the app's **Secrets** (Streamlit Cloud: "
            "⋮ → Settings → Secrets):\n\n```\nbing_api_key = \"...\"\ndata_sheet_id = \"...\"\n```\n"
            "The API key is in Bing Webmaster Tools → Settings → API access.")


def render(dates, traffic, section_filter, controls=None):
    from data import bing
    from data.gsc import fetch_gsc_daily_totals, fetch_gsc_page_summary

    controls = controls or {}
    gran = controls.get("granularity", "Daily")
    if not bing.configured():
        _setup_help()
        return
    st.caption("How binaytara.org does in **Bing** (which also feeds Microsoft Copilot, DuckDuckGo and "
               "Yahoo). Source: Bing Webmaster Tools, saved to the Google Sheet so history is kept beyond "
               "Bing's ~8 months.")

    with st.spinner("Loading Bing data..."):
        daily, pages, queries, crawl = (bing.load("daily"), bing.load("pages"),
                                        bing.load("queries"), bing.load("crawl"))
    if daily.empty:
        st.warning("Bing returned no data.")
        return
    cs, ce, ps, pe = dates["curr_start"], dates["curr_end"], dates["prev_start"], dates["prev_end"]
    show_cmp = dates.get("show_comparison", True)
    first = daily["date"].min()
    if pd.Timestamp(cs) < first:
        st.info(f"Bing data starts on {fmt_range(first, first)}; earlier days in this range are empty.")

    # ── 1. Headline ──────────────────────────────────────────
    d_cur, d_prev = _in(daily, "date", cs, ce), _in(daily, "date", ps, pe)
    g_cur = fetch_gsc_daily_totals(cs, ce)
    g_prev = fetch_gsc_daily_totals(ps, pe) if show_cmp else pd.DataFrame()

    def tot(df):
        c, i = float(df["clicks"].sum()), float(df["impressions"].sum())
        return c, i, (c / i * 100 if i else None)
    bc, bi, bctr = tot(d_cur)
    pc, pi, pctr = tot(d_prev) if show_cmp and not d_prev.empty else (None, None, None)
    gc = float(g_cur["clicks"].sum()) if not g_cur.empty else 0
    gp = float(g_prev["clicks"].sum()) if show_cmp and not g_prev.empty else None
    share = bc / (bc + gc) * 100 if (bc + gc) else None
    share_p = pc / (pc + gp) * 100 if pc is not None and gp is not None and (pc + gp) else None

    st.subheader("Bing at a glance (whole site)")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Bing clicks", f"{bc:,.0f}", delta=_delta(bc, pc) if show_cmp else None)
    m2.metric("Bing impressions", f"{bi:,.0f}", delta=_delta(bi, pi) if show_cmp else None)
    m3.metric("Bing CTR", f"{bctr:.2f}%" if bctr is not None else "—",
              delta=f"{bctr - pctr:+.2f} pts" if bctr is not None and pctr is not None else None)
    m4.metric("Bing share of search clicks", f"{share:.1f}%" if share is not None else "—",
              delta=f"{share - share_p:+.1f} pts" if share is not None and share_p is not None else None,
              help="Bing clicks ÷ (Bing clicks + Google clicks). Google clicks from Search Console.")
    st.caption("Bing doesn't split its data by device or country. For Bing visitors by device, see the "
               "UX (Clarity) tab, traffic source 'bing'.")

    # ── 2. Trend: Bing vs Google ─────────────────────────────
    st.divider()
    st.subheader(f"Bing vs Google clicks ({gran.lower()})")
    t = d_cur[["date", "clicks"]].rename(columns={"clicks": "bing"})
    if not g_cur.empty:
        t = t.merge(g_cur[["date", "clicks"]].rename(columns={"clicks": "google"}), on="date", how="outer")
    t = t.fillna(0).sort_values("date")
    if not t.empty:
        rs = resample_timeseries(t, "date", gran, sum_cols=[c for c in ["bing", "google"] if c in t.columns])
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=rs["date"], y=rs["bing"], name="Bing clicks", line=dict(color=BING_COLOR, width=2.5),
                                 hovertemplate="%{y:,.0f}<extra>Bing</extra>"))
        if "google" in rs.columns:
            fig.add_trace(go.Scatter(x=rs["date"], y=rs["google"], name="Google clicks (right axis)", yaxis="y2",
                                     line=dict(color=REGULAR_COLOR, width=1.5, dash="dot"),
                                     hovertemplate="%{y:,.0f}<extra>Google</extra>"))
        fig.update_layout(height=360, hovermode="x unified", margin=dict(l=40, r=50, t=20, b=30),
                          yaxis=dict(title="Bing", rangemode="tozero"),
                          yaxis2=dict(title="Google", overlaying="y", side="right", rangemode="tozero", showgrid=False),
                          legend=dict(orientation="h", y=1.08, x=1, xanchor="right"))
        st.plotly_chart(fig, width="stretch")
        st.caption("Two scales: Google brings far more clicks, so its line uses the right axis. If the lines "
                   "split apart, something changed on one engine only.")

    # ── 3. Templates & sections ──────────────────────────────
    st.divider()
    st.subheader("Where Bing differs from Google: by page template")
    wk_cur, wk_prev = _in(pages, "week_end", cs, ce), _in(pages, "week_end", ps, pe)
    for df in (wk_cur, wk_prev):
        if not df.empty:
            df["path"] = df["page"].map(normalize_path)
            df["section"] = df["path"].map(classify_section)
            df["template"] = df["path"].map(classify_template)
    if section_filter and "All Sections" not in section_filter:
        wk_cur = wk_cur[wk_cur["section"].isin(section_filter)] if not wk_cur.empty else wk_cur
        wk_prev = wk_prev[wk_prev["section"].isin(section_filter)] if not wk_prev.empty else wk_prev
    if wk_cur.empty:
        st.info("No weekly Bing page data in this range (Bing reports pages by week; the newest week "
                "ends on a Friday). Pick a longer range.")
    else:
        weeks = sorted(wk_cur["week_end"].dt.date.unique())
        tg = _weekly_group(wk_cur, ["template", "section"])
        if show_cmp and not wk_prev.empty:
            tp = _weekly_group(wk_prev, ["template", "section"])[["template", "clicks"]].rename(
                columns={"clicks": "clicks_prev"})
            tg = tg.merge(tp, on="template", how="left").fillna({"clicks_prev": 0})
            tg["clicks_change"] = tg["clicks"] - tg["clicks_prev"]
        gsc = fetch_gsc_page_summary(cs, ce)
        if not gsc.empty:
            gsc = gsc.copy()
            gsc["template"] = gsc["page"].map(classify_template)
            gt = gsc.groupby("template", as_index=False).agg(google_clicks=("gsc_clicks", "sum"))
            tg = tg.merge(gt, on="template", how="left").fillna({"google_clicks": 0})
            tg["bing_share_pct"] = (tg["clicks"] / (tg["clicks"] + tg["google_clicks"]).where(
                (tg["clicks"] + tg["google_clicks"]) > 0) * 100).round(1)
        tg = tg.sort_values("clicks", ascending=False)
        site_share = share
        st.dataframe(tg.rename(columns={
            "template": "Template", "section": "Section", "clicks": "Bing clicks", "impressions": "Bing impressions",
            "ctr": "Bing CTR %", "avg_position": "Bing avg position", "clicks_prev": "Bing clicks (prev)",
            "clicks_change": "Change", "google_clicks": "Google clicks", "bing_share_pct": "Bing share %"}),
            hide_index=True, width="stretch")
        st.caption(f"Bing weeks counted: {len(weeks)} (weeks ending {weeks[0]:%d %b} – {weeks[-1]:%d %b %Y}). "
                   "Bing lists only its top pages each week (about 50–100), so small templates may be missing. "
                   + (f"Site-wide Bing share is {site_share:.1f}%: a template far below that is weaker on Bing "
                      "than on Google (check Bing indexing and titles); far above means Bing likes it more."
                      if site_share is not None else ""))

        # Top pages with Google comparison
        with st.expander("Top pages on Bing, with Google clicks"):
            pg = _weekly_group(wk_cur, ["path", "template"])
            if not gsc.empty:
                gsc["path"] = gsc["page"].map(normalize_path)
                gp_ = gsc.groupby("path", as_index=False).agg(google_clicks=("gsc_clicks", "sum"))
                pg = pg.merge(gp_, on="path", how="left").fillna({"google_clicks": 0})
            pg = add_event_label(pg, path_col="path", col="event")
            st.dataframe(pg.sort_values("clicks", ascending=False).head(200), hide_index=True, width="stretch")

    # ── 4. Queries ───────────────────────────────────────────
    st.divider()
    st.subheader("Bing searches")
    q_cur, q_prev = _in(queries, "week_end", cs, ce), _in(queries, "week_end", ps, pe)
    if q_cur.empty:
        st.info("No weekly Bing query data in this range.")
    else:
        qg = _weekly_group(q_cur, ["query"])
        if show_cmp and not q_prev.empty:
            qp = _weekly_group(q_prev, ["query"])[["query", "clicks"]].rename(columns={"clicks": "clicks_prev"})
            qg = qg.merge(qp, on="query", how="outer").fillna({"clicks": 0, "clicks_prev": 0, "impressions": 0})
            qg["clicks_change"] = qg["clicks"] - qg["clicks_prev"]
        rx = "|".join(BRANDED_TERMS)
        qg["branded"] = qg["query"].str.lower().str.contains(rx, regex=True, na=False)
        b = qg.loc[qg["branded"], "clicks"].sum()
        tot_c = qg["clicks"].sum()
        st.markdown(f"Branded searches (Binaytara, TCN, OncoBlast, ...) bring **{b:,.0f} of {tot_c:,.0f}** "
                    f"Bing clicks from listed queries ({(b / tot_c * 100 if tot_c else 0):.0f}%).")
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Top searches**")
            st.dataframe(qg.sort_values("clicks", ascending=False).head(50).drop(columns=["branded"]),
                         hide_index=True, width="stretch", height=380)
        with c2:
            st.markdown("**Almost there on Bing** (position 4–15, unbranded)")
            sd = qg[(~qg["branded"]) & qg["avg_position"].between(4, 15) & (qg["impressions"] >= MIN_IMPR_STRIKING)]
            st.dataframe(sd.sort_values("impressions", ascending=False).head(50).drop(columns=["branded"]),
                         hide_index=True, width="stretch", height=380)
            st.caption(f"Shown {MIN_IMPR_STRIKING}+ times, average position 4–15: a better title or content "
                       "could move these onto Bing's top 3.")

    # ── 5. Crawl & index health ──────────────────────────────
    st.divider()
    st.subheader("Bing crawling and index")
    if crawl.empty:
        st.info("No crawl data.")
    else:
        cr = _in(crawl, "date", cs, ce)
        if cr.empty:
            cr = crawl.tail(30)
        last = crawl.iloc[-1]
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Pages in Bing's index", f"{last.get('in_index', 0):,.0f}",
                  help=f"Latest day: {pd.Timestamp(last['date']):%d %b %Y}")
        k2.metric("Pages crawled / day", f"{cr['crawled_pages'].mean():,.0f}" if "crawled_pages" in cr else "—")
        k3.metric("4xx errors (range)", f"{cr['code4xx'].sum():,.0f}" if "code4xx" in cr else "—")
        k4.metric("5xx errors (range)", f"{cr['code5xx'].sum():,.0f}" if "code5xx" in cr else "—")
        fig = go.Figure()
        for col, name, color, dash in [("crawled_pages", "Crawled", BING_COLOR, None),
                                       ("in_index", "In index", BRAND_NAVY, "dot"),
                                       ("code4xx", "4xx", "#C0392B", None), ("code5xx", "5xx", "#7B241C", "dash")]:
            if col in cr.columns:
                fig.add_trace(go.Scatter(x=cr["date"], y=cr[col], name=name, line=dict(color=color, dash=dash)))
        fig.update_layout(height=320, hovermode="x unified", margin=dict(l=40, r=20, t=20, b=30),
                          legend=dict(orientation="h", y=1.1, x=1, xanchor="right"))
        st.plotly_chart(fig, width="stretch")
        st.caption("A falling 'in index' line or rising 4xx/5xx means Bing is losing pages: check "
                   "Bing Webmaster Tools → URL inspection for examples.")

    # ── 6. Copilot citations (Bing AI Performance, CSV upload) ──
    st.divider()
    st.subheader("Copilot / Bing AI citations")
    _ai_citations(cs, ce)

    # ── Export ───────────────────────────────────────────────
    with st.expander("⬇ Download Bing data"):
        for name, df in [("bing_daily", d_cur), ("bing_pages_weekly", wk_cur), ("bing_queries_weekly", q_cur),
                         ("bing_crawl", crawl)]:
            if df is not None and not df.empty:
                st.download_button(f"{name}.xlsx", to_excel_bytes(df, name[:31]),
                                   file_name=make_filename(name, cs, ce), key=f"dl_{name}")
