"""
Binaytara SEO Monitor — Google AI answers (AI Overviews + AI Mode) calculations.

Pure pandas functions (no Streamlit, no API calls) so they can be tested on their own.

Terms used everywhere:
  all      = every Google web result for the site (Search Console's default "overall" scope,
             which already includes AI answers)
  ai       = AI Overviews + AI Mode only (scope "generativeAi")
  regular  = all − ai: the ordinary (non-AI) results. Google counts the two scopes slightly
             differently (one impression per property per query), so this is a close estimate,
             not an exact split. Values are clipped at 0.
"""
from datetime import date
import numpy as np
import pandas as pd

from config import (AI_DATA_START, AI_DEPENDENT_SHARE, AI_DEPENDENT_MIN_CLICKS, AI_LOW_CTR,
                    AI_LOW_CTR_MIN_IMPRESSIONS, AI_NOT_CITED_MAX_POSITION,
                    AI_NOT_CITED_MIN_IMPRESSIONS, AI_MOVE_MIN_CLICKS)
from data.processing import normalize_path, classify_section, aggregate_gsc_by_path


# ── Date window ───────────────────────────────────────────────────

def ai_window(start, end):
    """Clamp [start, end] to the days Google has AI data for.
    Returns (start, end, clamped) or None when the whole range is before AI_DATA_START."""
    s, e = str(start)[:10], str(end)[:10]
    if e < AI_DATA_START:
        return None
    if s < AI_DATA_START:
        return AI_DATA_START, e, True
    return s, e, False


def comparable_previous(prev_start, prev_end):
    """The comparison period is used only if it lies fully inside the AI data window,
    so both periods are the same length and fully covered."""
    return str(prev_start)[:10] >= AI_DATA_START and str(prev_end)[:10] >= str(prev_start)[:10]


# ── Daily series ──────────────────────────────────────────────────

def build_daily(overall, ai):
    """One row per day: clicks/impressions for all results, AI answers and regular results."""
    cols = ["date", "clicks_all", "impr_all", "clicks_ai", "impr_ai",
            "clicks_regular", "impr_regular", "ai_click_share"]
    if overall is None or overall.empty:
        return pd.DataFrame(columns=cols)
    o = overall[["date", "clicks", "impressions"]].rename(
        columns={"clicks": "clicks_all", "impressions": "impr_all"})
    if ai is None or ai.empty:
        a = pd.DataFrame({"date": o["date"], "clicks_ai": 0, "impr_ai": 0})
    else:
        a = ai[["date", "clicks", "impressions"]].rename(
            columns={"clicks": "clicks_ai", "impressions": "impr_ai"})
    d = o.merge(a, on="date", how="left")
    for c in ["clicks_all", "impr_all", "clicks_ai", "impr_ai"]:
        d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0)
    d["clicks_regular"] = (d["clicks_all"] - d["clicks_ai"]).clip(lower=0)
    d["impr_regular"] = (d["impr_all"] - d["impr_ai"]).clip(lower=0)
    d["ai_click_share"] = np.where(d["clicks_all"] > 0, d["clicks_ai"] / d["clicks_all"], np.nan)
    return d[cols].sort_values("date").reset_index(drop=True)


def totals(daily):
    """Period totals and ratios from build_daily output (None when empty)."""
    if daily is None or daily.empty:
        return None
    t = {k: float(daily[k].sum()) for k in
         ["clicks_all", "impr_all", "clicks_ai", "impr_ai", "clicks_regular", "impr_regular"]}
    t["ctr_ai"] = t["clicks_ai"] / t["impr_ai"] if t["impr_ai"] else None
    t["ctr_regular"] = t["clicks_regular"] / t["impr_regular"] if t["impr_regular"] else None
    t["ai_click_share"] = t["clicks_ai"] / t["clicks_all"] if t["clicks_all"] else None
    t["ai_impr_share"] = t["impr_ai"] / t["impr_all"] if t["impr_all"] else None
    return t


def contribution(cur, prev):
    """How much of the change in Google clicks came from AI answers vs regular results."""
    if not cur or not prev:
        return None
    d_ai = cur["clicks_ai"] - prev["clicks_ai"]
    d_reg = cur["clicks_regular"] - prev["clicks_regular"]
    return {"ai": d_ai, "regular": d_reg, "total": cur["clicks_all"] - prev["clicks_all"]}


# ── Weekly series and correlation ─────────────────────────────────

def weekly_full(daily, cols):
    """Sum `cols` into Monday–Sunday weeks, keeping only weeks with all 7 days.
    Partial weeks at the edges would look like drops and distort the correlation."""
    if daily is None or daily.empty:
        return pd.DataFrame(columns=["week_start", *cols])
    d = daily.copy()
    d["date"] = pd.to_datetime(d["date"])
    d = d.set_index("date").sort_index()
    w = d[cols].resample("W-SUN").sum()
    n = d[cols[0]].resample("W-SUN").count()
    w = w[n == 7]
    w.index = w.index - pd.Timedelta(days=6)   # label each week by its Monday
    return w.reset_index().rename(columns={"date": "week_start"})


def pearson(a, b):
    """Pearson r, or None when there are fewer than 3 pairs or a series is constant."""
    x = pd.concat([pd.Series(a).reset_index(drop=True), pd.Series(b).reset_index(drop=True)],
                  axis=1).replace([np.inf, -np.inf], np.nan).dropna()
    if len(x) < 3 or x.iloc[:, 0].std() == 0 or x.iloc[:, 1].std() == 0:
        return None
    return float(np.corrcoef(x.iloc[:, 0], x.iloc[:, 1])[0, 1])


def strength(r):
    """Plain-English reading of a correlation."""
    if r is None:
        return "not enough data"
    a = abs(r)
    word = "strong" if a >= 0.6 else "moderate" if a >= 0.3 else "weak or none"
    if a < 0.3:
        return "weak or none: they move independently"
    return f"{word}, " + ("they move together" if r > 0 else "they move in opposite directions")


def correlation_table(weekly, pairs):
    """For each (label_a, col_a, label_b, col_b): r on weekly totals (shared trend) and
    r on week-over-week % changes (do the weekly ups and downs line up?)."""
    rows = []
    for la, ca, lb, cb in pairs:
        if ca not in weekly.columns or cb not in weekly.columns:
            continue
        r_lvl = pearson(weekly[ca], weekly[cb])
        r_chg = pearson(weekly[ca].pct_change(), weekly[cb].pct_change())
        rows.append({"Compared": f"{la} ↔ {lb}",
                     "Weekly totals (r)": r_lvl,
                     "Week-to-week changes (r)": r_chg,
                     "What it means": strength(r_chg if r_chg is not None else r_lvl)})
    return pd.DataFrame(rows)


def indexed(weekly, cols):
    """Each column as an index where the first full week = 100 (puts different scales on one axis)."""
    out = weekly[["week_start"]].copy()
    for c in cols:
        base = weekly[c].iloc[0] if len(weekly) else 0
        out[c] = weekly[c] / base * 100 if base else np.nan
    return out


# ── Pages ─────────────────────────────────────────────────────────

def _ai_by_path(ai_pages):
    if ai_pages is None or ai_pages.empty:
        return pd.DataFrame(columns=["_join_path", "ai_clicks", "ai_impressions"])
    d = ai_pages.copy()
    d["_join_path"] = d["page"].apply(normalize_path)
    for c in ["ai_clicks", "ai_impressions"]:
        d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0)
    return d.groupby("_join_path", as_index=False)[["ai_clicks", "ai_impressions"]].sum()


def _one_period(all_pages, ai_pages):
    a = aggregate_gsc_by_path(all_pages)
    t = a.merge(_ai_by_path(ai_pages), on="_join_path", how="outer")
    for c in ["gsc_clicks", "gsc_impressions", "ai_clicks", "ai_impressions"]:
        t[c] = pd.to_numeric(t[c], errors="coerce").fillna(0)
    t["regular_clicks"] = (t["gsc_clicks"] - t["ai_clicks"]).clip(lower=0)
    t["regular_impressions"] = (t["gsc_impressions"] - t["ai_impressions"]).clip(lower=0)
    return t


def movement(d_ai, d_reg):
    if d_ai > 0 and d_reg > 0: return "Both up"
    if d_ai < 0 and d_reg < 0: return "Both down"
    if d_ai > 0 and d_reg < 0: return "AI up, regular down"
    if d_ai < 0 and d_reg > 0: return "AI down, regular up"
    return "No change in one of them"


def page_flags(r):
    """Labels that point at an action. A page can have more than one."""
    f = []
    clicks, ai_c = r.get("gsc_clicks", 0) or 0, r.get("ai_clicks", 0) or 0
    ai_i = r.get("ai_impressions", 0) or 0
    if clicks >= AI_DEPENDENT_MIN_CLICKS and ai_c / clicks >= AI_DEPENDENT_SHARE:
        f.append("AI-dependent")
    if ai_i >= AI_LOW_CTR_MIN_IMPRESSIONS and ai_c / ai_i < AI_LOW_CTR:
        f.append("Cited, rarely clicked")
    pos = r.get("gsc_position")
    if (ai_i == 0 and pos is not None and not pd.isna(pos) and pos <= AI_NOT_CITED_MAX_POSITION
            and (r.get("gsc_impressions", 0) or 0) >= AI_NOT_CITED_MIN_IMPRESSIONS):
        f.append("Ranks, not cited")
    return ", ".join(f)


def page_table(all_cur, ai_cur, all_prev=None, ai_prev=None):
    """One row per page: all/AI/regular clicks and impressions, CTRs, share of clicks from
    AI, flags and, with a previous period, the change in AI and regular clicks."""
    t = _one_period(all_cur, ai_cur)
    if t.empty:
        return pd.DataFrame()
    t["ai_ctr"] = np.where(t["ai_impressions"] > 0, t["ai_clicks"] / t["ai_impressions"].where(t["ai_impressions"] > 0), np.nan)
    t["regular_ctr"] = np.where(t["regular_impressions"] > 0,
                                t["regular_clicks"] / t["regular_impressions"].where(t["regular_impressions"] > 0), np.nan)
    t["ai_click_share"] = np.where(t["gsc_clicks"] > 0, t["ai_clicks"] / t["gsc_clicks"].where(t["gsc_clicks"] > 0), np.nan)
    has_prev = all_prev is not None and not all_prev.empty
    if has_prev:
        p = _one_period(all_prev, ai_prev)[["_join_path", "ai_clicks", "regular_clicks", "gsc_clicks"]].rename(
            columns={"ai_clicks": "ai_clicks_prev", "regular_clicks": "regular_clicks_prev",
                     "gsc_clicks": "gsc_clicks_prev"})
        t = t.merge(p, on="_join_path", how="outer")
        num = ["gsc_clicks", "gsc_impressions", "ai_clicks", "ai_impressions", "regular_clicks",
               "regular_impressions", "ai_clicks_prev", "regular_clicks_prev", "gsc_clicks_prev"]
        t[num] = t[num].apply(pd.to_numeric, errors="coerce").fillna(0)
        t["ai_clicks_change"] = t["ai_clicks"] - t["ai_clicks_prev"]
        t["regular_clicks_change"] = t["regular_clicks"] - t["regular_clicks_prev"]
        t["movement"] = [movement(a, b) for a, b in zip(t["ai_clicks_change"], t["regular_clicks_change"])]
    t["page_path"] = t["_join_path"]
    t["section"] = t["page_path"].apply(classify_section)
    t["flags"] = t.apply(page_flags, axis=1)
    return t.drop(columns=["_join_path"]).sort_values("ai_impressions", ascending=False).reset_index(drop=True)


def moving_pages(pages):
    """Pages big enough to read a direction from (20+ Google clicks in either period)."""
    if pages is None or pages.empty or "movement" not in pages.columns:
        return pd.DataFrame()
    m = pages[(pages["gsc_clicks"] >= AI_MOVE_MIN_CLICKS) | (pages["gsc_clicks_prev"] >= AI_MOVE_MIN_CLICKS)]
    return m.copy()


def section_summary(pages):
    """AI vs regular clicks per site section, from the page table."""
    if pages is None or pages.empty:
        return pd.DataFrame()
    agg = {"gsc_clicks": "sum", "ai_clicks": "sum", "ai_impressions": "sum",
           "regular_clicks": "sum", "regular_impressions": "sum"}
    has_prev = "ai_clicks_prev" in pages.columns
    if has_prev:
        agg.update({"ai_clicks_prev": "sum", "regular_clicks_prev": "sum"})
    s = pages.groupby("section", as_index=False).agg(agg)
    s["ai_click_share"] = np.where(s["gsc_clicks"] > 0, s["ai_clicks"] / s["gsc_clicks"].where(s["gsc_clicks"] > 0), np.nan)
    s["ai_ctr"] = np.where(s["ai_impressions"] > 0, s["ai_clicks"] / s["ai_impressions"].where(s["ai_impressions"] > 0), np.nan)
    s["regular_ctr"] = np.where(s["regular_impressions"] > 0,
                                s["regular_clicks"] / s["regular_impressions"].where(s["regular_impressions"] > 0), np.nan)
    if has_prev:
        s["ai_clicks_change"] = s["ai_clicks"] - s["ai_clicks_prev"]
        s["regular_clicks_change"] = s["regular_clicks"] - s["regular_clicks_prev"]
    return s.sort_values("gsc_clicks", ascending=False).reset_index(drop=True)
