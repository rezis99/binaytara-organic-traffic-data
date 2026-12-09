"""
Binaytara SEO Monitor — Overview section: traffic by channel.
Every GA4 channel group with its users, sessions, share of the total and change
versus the comparison period. Follows the sidebar's dates, comparison toggle and
sections; the channels picked in the sidebar are marked and totalled.
"""
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from config import BRAND_NAVY, BRAND_GREEN, BRAND_RED
from export import to_excel_bytes

PREV_COLOR = "#B8C0CC"  # muted gray: previous period recedes behind the current one


def _pct(c, p):
    return (c - p) / p * 100 if p else None


def _delta(c, p):
    if p is None:
        return None
    pct = _pct(c, p)
    return f"{c - p:+,}" + (f" ({pct:+.0f}%)" if pct is not None else "")


def _change_color(v):
    if isinstance(v, (int, float)) and not pd.isna(v):
        if v > 0: return f"color:{BRAND_GREEN};font-weight:600"
        if v < 0: return f"color:{BRAND_RED};font-weight:600"
    return ""


def build_channel_table(curr, prev, selected):
    """One row per channel: current/previous users and sessions, shares and changes.
    `prev` may be None (comparison off). Shares are of the sum of all channel rows."""
    t = curr.rename(columns={"totalUsers": "Users", "sessions": "Sessions", "channel": "Channel"})
    u_tot, s_tot = t["Users"].sum(), t["Sessions"].sum()
    t["Users share %"] = (t["Users"] / u_tot * 100).round(1) if u_tot else 0.0
    t["Sessions share %"] = (t["Sessions"] / s_tot * 100).round(1) if s_tot else 0.0
    if prev is not None:
        p = prev.rename(columns={"totalUsers": "Prev users", "sessions": "Prev sessions",
                                 "channel": "Channel"})
        t = t.merge(p, on="Channel", how="outer")
        for c in ["Users", "Sessions", "Prev users", "Prev sessions"]:
            t[c] = pd.to_numeric(t[c], errors="coerce").fillna(0).astype(int)
        t[["Users share %", "Sessions share %"]] = t[["Users share %", "Sessions share %"]].fillna(0.0)
        pu_tot = t["Prev users"].sum()
        t["Prev users share %"] = (t["Prev users"] / pu_tot * 100).round(1) if pu_tot else 0.0
        t["Users change"] = t["Users"] - t["Prev users"]
        t["Users % change"] = [_pct(c, p) for c, p in zip(t["Users"], t["Prev users"])]
        t["Share change (pts)"] = (t["Users share %"] - t["Prev users share %"]).round(1)
        t["Sessions change"] = t["Sessions"] - t["Prev sessions"]
        t["Sessions % change"] = [_pct(c, p) for c, p in zip(t["Sessions"], t["Prev sessions"])]
    t.insert(0, "In sidebar", t["Channel"].isin(selected).map({True: "✓", False: ""}))
    return t.sort_values("Users", ascending=False).reset_index(drop=True)


def render_channel_breakdown(dates, section_filter, controls):
    from data.ga4 import fetch_channel_breakdown, fetch_users_total_channels

    cs, ce = dates["curr_start"], dates["curr_end"]
    ps, pe = dates["prev_start"], dates["prev_end"]
    show_cmp = dates.get("show_comparison", True)
    selected = tuple(controls.get("selected_channels") or ["Organic Search"])
    sections = tuple(section_filter or ["All Sections"])

    st.subheader("Traffic by channel")
    with st.spinner("Loading channel breakdown..."):
        curr = fetch_channel_breakdown(cs, ce, sections)
        prev = fetch_channel_breakdown(ps, pe, sections) if show_cmp else None
        all_c = fetch_users_total_channels(cs, ce, (), sections)
        sel_c = fetch_users_total_channels(cs, ce, selected, sections)
        all_p = fetch_users_total_channels(ps, pe, (), sections) if show_cmp else None
        sel_p = fetch_users_total_channels(ps, pe, selected, sections) if show_cmp else None

    if curr.empty:
        st.info("No GA4 traffic for this date range and section filter.")
        return

    table = build_channel_table(curr, prev, selected)
    org = table[table["Channel"] == "Organic Search"]

    # ── Headline numbers (true deduplicated GA4 totals) ──
    sel_label = selected[0] if len(selected) == 1 else f"Selected channels ({len(selected)})"
    m1, m2, m3 = st.columns(3)
    m1.metric("Users, all channels", f"{all_c:,}", delta=_delta(all_c, all_p))
    m2.metric(f"Users, {sel_label}", f"{sel_c:,}", delta=_delta(sel_c, sel_p),
              help="Channels picked under 'Traffic channels' in the sidebar: " + ", ".join(selected))
    if not org.empty:
        share = org["Users share %"].iloc[0]
        d = (f"{org['Share change (pts)'].iloc[0]:+.1f} pts"
             if show_cmp and "Share change (pts)" in org.columns else None)
        m3.metric("Organic Search share of users", f"{share:.1f}%", delta=d)
    else:
        m3.metric("Organic Search share of users", "0.0%")

    # ── Table ──
    cols = ["In sidebar", "Channel", "Users", "Users share %"]
    if show_cmp:
        cols += ["Prev users", "Users change", "Users % change", "Share change (pts)"]
    cols += ["Sessions", "Sessions share %"]
    if show_cmp:
        cols += ["Prev sessions", "Sessions change", "Sessions % change"]
    disp = table[cols]
    fmts = {"Users share %": "{:.1f}%", "Sessions share %": "{:.1f}%"}
    change_cols = []
    if show_cmp:
        pct_fmt = lambda v: f"{v:+.0f}%" if pd.notna(v) else "new"
        fmts.update({"Users % change": pct_fmt, "Sessions % change": pct_fmt,
                     "Share change (pts)": "{:+.1f}",
                     "Users change": "{:+,}", "Sessions change": "{:+,}"})
        change_cols = ["Users change", "Users % change", "Share change (pts)",
                       "Sessions change", "Sessions % change"]
    sty = disp.style.format(fmts, thousands=",")
    if change_cols:
        sty = sty.map(_change_color, subset=change_cols)
    st.dataframe(sty, width='stretch', hide_index=True)

    # ── Chart: users per channel, current vs previous ──
    ch = table.sort_values("Users", ascending=True)  # largest at the top of a horizontal bar
    fig = go.Figure()
    if show_cmp:
        fig.add_trace(go.Bar(y=ch["Channel"], x=ch["Prev users"], orientation="h",
                             name=f"Previous ({ps} to {pe})", marker_color=PREV_COLOR,
                             hovertemplate="%{y}: %{x:,} users<extra>Previous</extra>"))
    fig.add_trace(go.Bar(y=ch["Channel"], x=ch["Users"], orientation="h",
                         name=f"Current ({cs} to {ce})", marker_color=BRAND_NAVY,
                         customdata=ch["Users share %"],
                         hovertemplate="%{y}: %{x:,} users (%{customdata:.1f}% share)<extra>Current</extra>"))
    fig.update_layout(barmode="group", height=max(260, 34 * len(ch) + 80),
                      bargap=0.25, bargroupgap=0.08,
                      legend=dict(orientation="h", y=1.02, x=1, xanchor="right", traceorder="reversed"),
                      margin=dict(l=10, r=20, t=30, b=30), xaxis_title="Users")
    st.plotly_chart(fig, width='stretch')

    st.caption("✓ marks the channels picked in the sidebar. Follows the sidebar's dates, comparison and sections.")
    with st.expander("ℹ️ How this is calculated"):
        st.markdown(
            "GA4 default channel groups. Each channel's users are GA4's deduplicated count for that "
            "channel; someone who arrived through two channels appears in both rows, so the rows add "
            "up to a bit more than 'Users, all channels' and the users shares are of that row sum. "
            "Sessions add up exactly. With sections chosen, a visitor counts toward a section if they "
            "viewed a page in it.")

    meta = (f"Binaytara SEO Monitor | Traffic by channel | {cs} to {ce}"
            + (f" vs {ps} to {pe}" if show_cmp else "")
            + f" | Sections: {', '.join(sections)}")
    st.download_button("⬇ Export channel breakdown", data=to_excel_bytes(table, "Channels", meta),
                       file_name=f"binaytara_channels_{cs}_to_{ce}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
