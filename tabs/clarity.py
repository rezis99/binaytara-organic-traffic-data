"""
Binaytara SEO Monitor — UX (Microsoft Clarity) tab.

Clarity shows how visitors behave on the page: how far they scroll, how long they are
active, and how often they rage-click, click on dead elements or bounce straight back.
Pages are judged by TEMPLATE (every TCN article together, every conference page together)
and by DEVICE, because a layout problem is fixed once in the template and usually hits
mobile and desktop differently. Single pages are only judged when they have enough
sessions.

Small samples never produce a red flag: a group is flagged only when its 95% confidence
interval lies entirely above the site-wide rate and it has at least CLARITY_MIN_SESSIONS
sessions.
"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go

from config import (CLARITY_MIN_SESSIONS, CLARITY_PAGE_MIN_SESSIONS, AI_SOURCES, BRAND_NAVY, BRAND_GRAY)
from data.clarity import aggregate, flag_issues, issue_cols, ISSUE_LABELS, wilson
from data.conferences import add_event_label
from export import to_excel_bytes, make_filename
from utils import fmt_range

TABS = ["clarity_runs", "clarity_template_device", "clarity_url",
        "clarity_channel_device", "clarity_source_device"]
DEVICE_COLORS = {"Mobile": "#C77C2E", "PC": BRAND_NAVY, "Desktop": BRAND_NAVY, "Tablet": "#2E8B57"}

NICE = {"template": "Template", "section": "Section", "Device": "Device", "sessions": "Sessions",
        "users": "Users", "bot_sessions": "Bot sessions", "scroll_depth": "Scroll depth %", "active_time": "Active time (s)",
        "total_time": "Total time (s)", "pages_per_session": "Pages / session", "issues": "Worse than site average",
        "path": "Page", "Channel": "Channel", "Source": "Source"}


@st.cache_data(ttl=600, max_entries=2, show_spinner=False)
def _load_all():
    from data import sheets
    out = {}
    for t in TABS:
        try:
            df = sheets.read_tab(t)
        except Exception:
            df = pd.DataFrame()
        for c in df.columns:
            if c.endswith(("_pct", "_count", "_base")) or c in ("sessions", "bot_sessions", "users", "scroll_depth",
                                                                 "active_time", "total_time", "pages_per_session",
                                                                 "num_days", "calls", "rows_written", "gap_hours_before"):
                df[c] = pd.to_numeric(df[c], errors="coerce")
        out[t] = df
    return out


def clarity_end(end):
    """Clarity has no reporting delay, unlike GA4/Search Console (whose newest DATA_LAG_DAYS days
    are hidden). When the range ends on the newest GA4/GSC day, include Clarity up to today."""
    from datetime import date, timedelta
    from config import DATA_LAG_DAYS
    return str(date.today()) if str(end)[:10] >= str(date.today() - timedelta(days=DATA_LAG_DAYS)) else end


def _pick_runs(runs, start, end):
    """Collections whose period overlaps [start, end] (UTC days)."""
    if runs.empty:
        return runs
    end = clarity_end(end)
    ok = runs[runs["status"].astype(str).str.startswith(("ok", "partial"))].copy()
    ok["_s"] = pd.to_datetime(ok["period_start_utc"], errors="coerce")
    ok["_e"] = pd.to_datetime(ok["period_end_utc"], errors="coerce")
    s, e = pd.Timestamp(start), pd.Timestamp(end) + pd.Timedelta(days=1)
    return ok[(ok["_e"] > s) & (ok["_s"] < e)]


def _rows(df, run_ids):
    if df.empty or "run_id" not in df.columns:
        return df
    return df[df["run_id"].astype(str).isin(set(map(str, run_ids)))]


def _fmt_table(g):
    g = g.copy()
    for c in issue_cols(g):
        g = g.rename(columns={c: ISSUE_LABELS[c[:-4]] + " %"})
    for c in g.columns:
        if g[c].dtype.kind == "f":
            g[c] = g[c].round(1)
    return g.rename(columns=NICE)


def _setup_help(status=""):
    st.info("Clarity is not connected yet. A Clarity **admin** creates the token (Clarity → Settings → "
            "Data Export → Generate new API token). Add it to the app's **Secrets**:\n\n"
            "```\nclarity_api_token = \"...\"\ndata_sheet_id = \"...\"\n```\n"
            "Clarity only keeps 3 days for the API, so the dashboard saves every collection to the Google "
            "Sheet; findings appear after the first collection." + (f"\n\nStatus: {status}" if status else ""))


def render(dates, traffic, section_filter, controls=None):
    from data import clarity, sheets
    if not (clarity.configured() and sheets.configured()):
        _setup_help()
        return
    st.caption("How visitors **behave** on binaytara.org, from Microsoft Clarity: scrolling, active time and "
               "frustration signals (rage clicks, dead clicks, quick backs). Judged by **page template** and "
               "**device**, so one fix in a template helps every page that uses it.")

    data = _load_all()
    runs = data["clarity_runs"]
    if runs.empty:
        _setup_help("no collection yet. The first one runs automatically within 30 minutes of opening "
                    "the dashboard (or from the daily GitHub job).")
        return
    cs, ce, ps, pe = dates["curr_start"], dates["curr_end"], dates["prev_start"], dates["prev_end"]
    cur_runs = _pick_runs(runs, cs, ce)
    prev_runs = _pick_runs(runs, ps, pe) if dates.get("show_comparison", True) else cur_runs.iloc[0:0]
    first = pd.to_datetime(runs["period_start_utc"], errors="coerce").min()

    # ── Coverage ────────────────────────────────────────────
    if cur_runs.empty:
        st.warning(f"No Clarity data for {fmt_range(cs, ce)}. Collection started on "
                   f"{first:%d %b %Y}; pick a range after that.")
        _collection_box(runs)
        return
    tmpl_all = _rows(data["clarity_template_device"], cur_runs["run_id"])
    days = float(cur_runs["num_days"].sum())
    tot_sessions = tmpl_all.loc[tmpl_all["Device"] == "All devices", "sessions"].sum() if not tmpl_all.empty else 0
    st.markdown(f"**Data used:** {len(cur_runs)} Clarity collection(s) covering about **{days:.0f} days** "
                f"({cur_runs['_s'].min():%d %b} – {cur_runs['_e'].max():%d %b %Y}, UTC), "
                f"**{tot_sessions:,.0f} sessions**. Groups under {CLARITY_MIN_SESSIONS} sessions show "
                "'not enough data' and are never flagged.")
    gaps = cur_runs["gap_hours_before"].fillna(0).sum()
    if gaps > 0:
        st.caption(f"⚠️ {gaps:.0f} hours inside this range were not collected (collections more than 3 days apart).")

    if section_filter and "All Sections" not in section_filter and not tmpl_all.empty:
        tmpl_all = tmpl_all[tmpl_all["section"].isin(section_filter)]

    # ── 1. Template scorecard ───────────────────────────────
    st.subheader("Page templates: where visitors struggle")
    allrows = tmpl_all[tmpl_all["Device"] == "All devices"]
    g = aggregate(allrows, ["template", "section"])
    if g.empty:
        st.info("No page data in these collections.")
    else:
        base = {c: (g[c] * g["sessions"]).sum() / g.loc[g[c].notna(), "sessions"].sum()
                for c in issue_cols(g) if g.loc[g[c].notna(), "sessions"].sum() > 0}
        g = flag_issues(g, base, CLARITY_MIN_SESSIONS)
        st.dataframe(_fmt_table(g), hide_index=True, width="stretch")
        st.caption("Rates are averages weighted by sessions. A template is listed under 'Worse than site average' "
                   "only when the difference is clear at 95% confidence, so it is not chance. "
                   "Site averages: " + ", ".join(f"{ISSUE_LABELS[c[:-4]]} {v:.1f}%" for c, v in base.items()))
        _how()

    # ── 2. Devices ──────────────────────────────────────────
    st.divider()
    st.subheader("Mobile vs desktop, per template")
    dev = aggregate(tmpl_all[tmpl_all["Device"] != "All devices"], ["template", "Device"])
    if dev.empty:
        st.info("No device data.")
    else:
        metric = st.selectbox("Compare", ["scroll_depth", "active_time"] + issue_cols(dev),
                              format_func=lambda c: NICE.get(c, ISSUE_LABELS.get(c[:-4], c) + " %"),
                              key="clar_dev_metric")
        big = dev[dev["sessions"] >= CLARITY_MIN_SESSIONS]
        order = big.groupby("template")["sessions"].sum().sort_values(ascending=False).index.tolist()[:12]
        fig = go.Figure()
        for d in sorted(big["Device"].unique()):
            s = big[big["Device"] == d].set_index("template").reindex(order)
            fig.add_trace(go.Bar(x=order, y=s[metric], name=d, marker_color=DEVICE_COLORS.get(d, BRAND_GRAY),
                                 customdata=s["sessions"],
                                 hovertemplate="%{x}<br>%{y:.1f}<br>%{customdata:,.0f} sessions<extra>" + d + "</extra>"))
        fig.update_layout(barmode="group", height=380, margin=dict(l=40, r=20, t=20, b=100),
                          legend=dict(orientation="h", y=1.08, x=1, xanchor="right"))
        st.plotly_chart(fig, width="stretch")
        st.caption(f"Only template × device groups with {CLARITY_MIN_SESSIONS}+ sessions are drawn.")
        gaps_ = _device_gaps(dev)
        if not gaps_.empty:
            st.markdown("**Clearly worse on one device** (95% confidence):")
            st.dataframe(gaps_, hide_index=True, width="stretch")
        with st.expander("Section × device table"):
            sec = aggregate(tmpl_all[tmpl_all["Device"] != "All devices"], ["section", "Device"])
            st.dataframe(_fmt_table(sec), hide_index=True, width="stretch")

    # ── 3. Fix first: pages with search traffic AND a clear problem ──
    st.divider()
    st.subheader("Fix first: pages with search traffic and a clear UX problem")
    urls = _rows(data["clarity_url"], cur_runs["run_id"])
    if urls.empty:
        st.info("No page rows.")
    else:
        if section_filter and "All Sections" not in section_filter:
            urls = urls[urls["section"].isin(section_filter)]
        pg = aggregate(urls, ["path", "template", "section"])
        base_all = {c: (pg[c] * pg["sessions"]).sum() / pg.loc[pg[c].notna(), "sessions"].sum()
                    for c in issue_cols(pg) if pg.loc[pg[c].notna(), "sessions"].sum() > 0}
        pg = flag_issues(pg, base_all, CLARITY_PAGE_MIN_SESSIONS)
        pg = pg[(pg["issues"] != "") & (pg["issues"] != "not enough data")]
        from data.gsc import fetch_gsc_page_summary
        from data.processing import normalize_path
        gsc = fetch_gsc_page_summary(cs, ce)
        if not gsc.empty:
            gsc = gsc.assign(path=gsc["page"].map(normalize_path)).groupby("path", as_index=False).agg(
                google_clicks=("gsc_clicks", "sum"))
            pg = pg.merge(gsc, on="path", how="left").fillna({"google_clicks": 0})
        pg = add_event_label(pg, path_col="path", col="event")
        pg = pg[pg["event"] != "Ended event"]       # ended conferences are never optimization targets
        sort_col = "google_clicks" if "google_clicks" in pg.columns else "sessions"
        pg = pg.sort_values(sort_col, ascending=False)
        if pg.empty:
            st.success("No single page has a clear problem with enough sessions in this range.")
        else:
            st.dataframe(_fmt_table(pg.head(100)).rename(columns={"google_clicks": "Google clicks"}),
                         hide_index=True, width="stretch")
            st.caption(f"Pages with {CLARITY_PAGE_MIN_SESSIONS}+ sessions whose problem rate is clearly above "
                       "the site average, sorted by Google clicks (most search visitors affected first). "
                       "Ended conferences are left out. Open the page in Clarity → Recordings, filtered by URL, "
                       "to watch what happens.")

    # ── 4. Channels and AI assistants ───────────────────────
    st.divider()
    st.subheader("Visitors by channel, and from AI assistants")
    ch = _rows(data["clarity_channel_device"], cur_runs["run_id"])
    src = _rows(data["clarity_source_device"], cur_runs["run_id"])
    c1, c2 = st.columns(2)
    with c1:
        if not ch.empty:
            cg = aggregate(ch, ["Channel"])
            st.markdown("**Engagement by channel**")
            st.dataframe(_fmt_table(cg), hide_index=True, width="stretch")
    with c2:
        if not src.empty:
            s = src.copy()
            s["ai"] = s["Source"].astype(str).str.lower().str.contains("|".join(AI_SOURCES), regex=True, na=False)
            ai = aggregate(s[s["ai"]], ["Source", "Device"])
            st.markdown("**AI assistants (ChatGPT, Copilot, Perplexity, Gemini, Claude ...)**")
            if ai.empty:
                st.caption("No visits from AI assistants in these collections.")
            else:
                st.dataframe(_fmt_table(ai), hide_index=True, width="stretch")
            bing_dev = aggregate(s[s["Source"].astype(str).str.lower().str.contains("bing")], ["Device"])
            if not bing_dev.empty:
                st.markdown("**Bing visitors by device**")
                st.dataframe(_fmt_table(bing_dev), hide_index=True, width="stretch")
    if not prev_runs.empty and not ch.empty:
        pch = _rows(data["clarity_channel_device"], prev_runs["run_id"])
        if not pch.empty:
            a, b = aggregate(ch, ["Channel"]), aggregate(pch, ["Channel"])
            m = a[["Channel", "sessions"]].merge(b[["Channel", "sessions"]], on="Channel", how="outer",
                                                  suffixes=("", "_prev")).fillna(0)
            m["per_day"] = m["sessions"] / max(days, 1)
            m["per_day_prev"] = m["sessions_prev"] / max(float(prev_runs["num_days"].sum()), 1)
            m["change_%"] = ((m["per_day"] / m["per_day_prev"].where(m["per_day_prev"] > 0) - 1) * 100).round(0)
            with st.expander("Sessions per day by channel vs the comparison period"):
                st.dataframe(m.round(1), hide_index=True, width="stretch")
                st.caption("Per day, because the two periods may have a different number of collected days.")

    _collection_box(runs)
    with st.expander("⬇ Download Clarity data for this range"):
        for name, df in [("clarity_templates", tmpl_all), ("clarity_pages", urls),
                         ("clarity_channels", ch), ("clarity_sources", src)]:
            if df is not None and not df.empty:
                st.download_button(f"{name}.xlsx", to_excel_bytes(df, name[:31]),
                                   file_name=make_filename(name, cs, ce), key=f"dl_{name}")


def _device_gaps(dev):
    """Template x issue where one device's rate is clearly (95%) above another's."""
    out = []
    for t, grp in dev.groupby("template"):
        grp = grp[grp["sessions"] >= CLARITY_MIN_SESSIONS]
        if len(grp) < 2:
            continue
        for c in issue_cols(grp):
            g2 = grp.dropna(subset=[c])
            if len(g2) < 2:
                continue
            hi, lo = g2.loc[g2[c].idxmax()], g2.loc[g2[c].idxmin()]
            hl, _ = wilson(hi[c], hi["sessions"])
            _, lh = wilson(lo[c], lo["sessions"])
            if hl is not None and lh is not None and hl > lh:
                out.append({"Template": t, "Problem": ISSUE_LABELS[c[:-4]],
                            "Worse on": hi["Device"], "Rate %": round(hi[c], 1),
                            "Better on": lo["Device"], "Rate % ": round(lo[c], 1),
                            "Sessions (worse)": int(hi["sessions"])})
    return pd.DataFrame(out)


def _how():
    with st.expander("ℹ️ How to read this"):
        st.markdown(
            "- **Scroll depth**: how far down the page visitors get, on average. Low on long articles = the "
            "top of the page doesn't pull people in, or the page is too long on mobile.\n"
            "- **Active time**: seconds visitors are actually interacting (not idle tabs).\n"
            "- **Rage clicks**: several fast clicks on one spot (frustration: something looks clickable but "
            "isn't, or is slow).\n- **Dead clicks**: clicks that do nothing.\n"
            "- **Quick backs**: a visitor opens a page and returns almost at once (didn't find what they "
            "expected; for search pages, compare the title/snippet with the page).\n"
            "- **Excessive scrolling**: scrolling up and down a lot, often looking for something.\n"
            "- **Script errors / error clicks**: JavaScript errors, a technical bug to send to the developers.\n\n"
            "Each % = share of sessions with that behaviour. Clarity collects data in UTC, in blocks of 1–3 days.")


def _collection_box(runs):
    from collector import clarity_status
    with st.expander("Clarity collection status"):
        try:
            due, n, hours, calls, gap = clarity_status(runs)
            from config import CLARITY_COLLECT_EVERY_DAYS
            st.markdown(f"Last collection ended **{hours:.0f} hours ago**; the next one runs when "
                        f"{CLARITY_COLLECT_EVERY_DAYS * 24} hours have passed. Clarity API calls used today "
                        f"(UTC): {calls} of 10 (plus any manual checks)."
                        if hours is not None else "No collection yet.")
        except Exception as e:
            st.caption(f"Status unavailable: {e}")
        show = [c for c in ["collected_at_utc", "period_start_utc", "period_end_utc", "num_days", "sessions",
                            "calls", "status", "errors", "source", "gap_hours_before"] if c in runs.columns]
        st.dataframe(runs[show].tail(30).iloc[::-1], hide_index=True, width="stretch")
