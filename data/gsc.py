"""
Binaytara SEO Monitor v3 — GSC Data Fetcher
Lightweight: section daily via API page filter. No bulk date×query.
"""
import streamlit as st
import pandas as pd
from auth import gsc_service
from config import (GSC_SITE_URL, GSC_ROW_LIMIT, GSC_QUERY_ROW_LIMIT,
                    CACHE_TTL_MAIN, CACHE_TTL_QUERY, CACHE_MAX_ENTRIES)
from utils import retry_on_ssl

def _query(body):
    """Rows for one Search Console request. Requests whose dates are final come from
    the on-disk store when saved there; otherwise Google is called and, if final, saved."""
    from data import store
    request = dict(body, siteUrl=GSC_SITE_URL)
    final = store.is_final(body.get("endDate"))
    if final:
        rows = store.get("gsc", request)
        if rows is not None:
            return rows
    rows = _query_api(body)
    if final:
        store.put("gsc", request, rows)
    return rows

@retry_on_ssl(max_retries=3, delay=2.0)
def _query_api(body):
    svc = gsc_service()
    return svc.searchanalytics().query(siteUrl=GSC_SITE_URL, body=body).execute().get("rows", [])

def _paginate(dimensions, start, end, row_limit, extra=None):
    all_rows, start_row = [], 0
    while True:
        body = {"startDate": start, "endDate": end, "dimensions": dimensions,
                "rowLimit": row_limit, "startRow": start_row}
        if extra: body.update(extra)
        rows = _query(body)
        if not rows: break
        all_rows.extend(rows)
        if len(rows) < row_limit: break
        start_row += row_limit
    return all_rows

# ── Tier 1: daily site totals (~180 rows) ─────────────────────────

@st.cache_data(ttl=CACHE_TTL_MAIN, max_entries=CACHE_MAX_ENTRIES, show_spinner=False)
def fetch_gsc_daily_totals(start, end):
    rows = _paginate(["date"], start, end, GSC_ROW_LIMIT)
    if not rows: return pd.DataFrame(columns=["date","clicks","impressions","ctr","position"])
    df = pd.DataFrame([{"date":r["keys"][0],"clicks":r["clicks"],"impressions":r["impressions"],
                        "ctr":r["ctr"],"position":r["position"]} for r in rows])
    df["date"] = pd.to_datetime(df["date"])
    df = df[(df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))]
    return df.sort_values("date").reset_index(drop=True)

# ── Tier 2: page summary (~6K rows) ──────────────────────────────

@st.cache_data(ttl=CACHE_TTL_MAIN, max_entries=CACHE_MAX_ENTRIES, show_spinner=False)
def fetch_gsc_page_summary(start, end):
    rows = _paginate(["page"], start, end, GSC_ROW_LIMIT)
    if not rows: return pd.DataFrame(columns=["page","gsc_clicks","gsc_impressions","gsc_ctr","gsc_position"])
    df = pd.DataFrame([{"page":r["keys"][0],"gsc_clicks":r["clicks"],"gsc_impressions":r["impressions"],
                        "gsc_ctr":r["ctr"],"gsc_position":r["position"]} for r in rows])
    return df[df["page"].str.contains("binaytara.org", na=False)].copy()

# ── Tier 2: section daily GSC (LIGHTWEIGHT: ~180 rows per section) ──

@st.cache_data(ttl=CACHE_TTL_MAIN, max_entries=20, show_spinner=False)
def fetch_section_daily_gsc(start, end, section_url_pattern):
    """Daily clicks/impressions for ONE section via page-contains filter."""
    extra = {"dimensionFilterGroups": [{"filters": [
        {"dimension": "page", "operator": "contains", "expression": section_url_pattern}]}]}
    rows = _paginate(["date"], start, end, GSC_ROW_LIMIT, extra)
    if not rows: return pd.DataFrame(columns=["date","clicks","impressions","ctr","position"])
    df = pd.DataFrame([{"date":r["keys"][0],"clicks":r["clicks"],"impressions":r["impressions"],
                        "ctr":r["ctr"],"position":r["position"]} for r in rows])
    df["date"] = pd.to_datetime(df["date"])
    df = df[(df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))]
    return df.sort_values("date").reset_index(drop=True)

# ── Tier 2: query totals (site-wide, ~25K rows) ──────────────────

@st.cache_data(ttl=CACHE_TTL_QUERY, max_entries=CACHE_MAX_ENTRIES, show_spinner=False)
def fetch_gsc_query_totals(start, end):
    rows = _paginate(["query"], start, end, GSC_QUERY_ROW_LIMIT)
    if not rows: return pd.DataFrame(columns=["query","clicks","impressions","ctr","position"])
    return pd.DataFrame([{"query":r["keys"][0],"clicks":r["clicks"],"impressions":r["impressions"],
                          "ctr":r["ctr"],"position":r["position"]} for r in rows])

@st.cache_data(ttl=CACHE_TTL_MAIN, max_entries=CACHE_MAX_ENTRIES, show_spinner=False)
def fetch_gsc_device_totals(start, end):
    rows = _paginate(["device"], start, end, 100)
    if not rows: return pd.DataFrame(columns=["device","clicks","impressions","ctr","position"])
    return pd.DataFrame([{"device":r["keys"][0].title(),"clicks":r["clicks"],"impressions":r["impressions"],
                          "ctr":r["ctr"],"position":r["position"]} for r in rows])

# ── Tier 3: on-demand page queries (~100-500 rows per page) ──────

@st.cache_data(ttl=CACHE_TTL_QUERY, max_entries=10, show_spinner=False)
def fetch_gsc_queries_for_page(page_url, start, end):
    extra = {"dimensionFilterGroups": [{"filters": [
        {"dimension": "page", "expression": page_url, "operator": "equals"}]}]}
    rows = _paginate(["page","query"], start, end, GSC_QUERY_ROW_LIMIT, extra)
    if not rows: return pd.DataFrame(columns=["query","clicks","impressions","ctr","position"])
    return pd.DataFrame([{"query":r["keys"][1],"clicks":r["clicks"],"impressions":r["impressions"],
                          "ctr":r["ctr"],"position":round(r["position"],1)} for r in rows])

# ── Tier 3: on-demand page daily GSC (~180 rows) ─────────────────

@st.cache_data(ttl=CACHE_TTL_QUERY, max_entries=10, show_spinner=False)
def fetch_page_daily_gsc(page_url, start, end):
    """Daily clicks/impressions for ONE page. On-demand only."""
    extra = {"dimensionFilterGroups": [{"filters": [
        {"dimension": "page", "expression": page_url, "operator": "equals"}]}]}
    rows = _paginate(["date","page"], start, end, GSC_ROW_LIMIT, extra)
    if not rows: return pd.DataFrame(columns=["date","clicks","impressions","ctr","position"])
    df = pd.DataFrame([{"date":r["keys"][0],"clicks":r["clicks"],"impressions":r["impressions"],
                        "ctr":r["ctr"],"position":r["position"]} for r in rows])
    df["date"] = pd.to_datetime(df["date"])
    return df.sort_values("date").reset_index(drop=True)

# ── Tier 3: position bucket (limited, behind button) ─────────────

@st.cache_data(ttl=CACHE_TTL_QUERY, max_entries=3, show_spinner=False)
def fetch_gsc_date_query_limited(start, end):
    """Date×query but ONLY for short ranges (max 60 days enforced by caller)."""
    rows = _paginate(["date","query"], start, end, GSC_QUERY_ROW_LIMIT)
    if not rows: return pd.DataFrame(columns=["date","query","clicks","impressions","ctr","position"])
    df = pd.DataFrame([{"date":r["keys"][0],"query":r["keys"][1],"clicks":r["clicks"],
                        "impressions":r["impressions"],"ctr":r["ctr"],"position":r["position"]} for r in rows])
    df["date"] = pd.to_datetime(df["date"])
    return df

# ── Google AI answers (AI Overviews + AI Mode) ───────────────────
# scope="generativeAi" returns clicks, impressions and CTR only (no position) and
# cannot be grouped or filtered by query. Data starts at config.AI_DATA_START.

_AI = {"scope": "generativeAi"}

def _ai_extra(page_pattern=None):
    extra = dict(_AI)
    if page_pattern:
        extra["dimensionFilterGroups"] = [{"filters": [
            {"dimension": "page", "operator": "contains", "expression": page_pattern}]}]
    return extra

@st.cache_data(ttl=CACHE_TTL_MAIN, max_entries=20, show_spinner=False)
def fetch_gsc_ai_daily(start, end, page_pattern=None):
    """Daily AI-answer clicks/impressions, site-wide or for pages containing `page_pattern`."""
    rows = _paginate(["date"], start, end, GSC_ROW_LIMIT, _ai_extra(page_pattern))
    if not rows: return pd.DataFrame(columns=["date","clicks","impressions"])
    df = pd.DataFrame([{"date":r["keys"][0],"clicks":r["clicks"],"impressions":r["impressions"]} for r in rows])
    df["date"] = pd.to_datetime(df["date"])
    df = df[(df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))]
    return df.sort_values("date").reset_index(drop=True)

@st.cache_data(ttl=CACHE_TTL_MAIN, max_entries=CACHE_MAX_ENTRIES, show_spinner=False)
def fetch_gsc_ai_page_summary(start, end):
    """AI-answer clicks/impressions per page (one row per URL Google reports)."""
    rows = _paginate(["page"], start, end, GSC_ROW_LIMIT, dict(_AI))
    if not rows: return pd.DataFrame(columns=["page","ai_clicks","ai_impressions"])
    df = pd.DataFrame([{"page":r["keys"][0],"ai_clicks":r["clicks"],"ai_impressions":r["impressions"]} for r in rows])
    return df[df["page"].str.contains("binaytara.org", na=False)].copy()

@st.cache_data(ttl=CACHE_TTL_MAIN, max_entries=CACHE_MAX_ENTRIES, show_spinner=False)
def fetch_gsc_ai_by(start, end, dimension):
    """AI-answer totals by 'device' or 'country'."""
    rows = _paginate([dimension], start, end, 1000, dict(_AI))
    if not rows: return pd.DataFrame(columns=[dimension,"clicks","impressions"])
    return pd.DataFrame([{dimension:r["keys"][0],"clicks":r["clicks"],"impressions":r["impressions"]} for r in rows])

@st.cache_data(ttl=CACHE_TTL_MAIN, max_entries=CACHE_MAX_ENTRIES, show_spinner=False)
def fetch_gsc_country_totals(start, end):
    """All-results (AI + regular) totals by country, to compare with the AI split."""
    rows = _paginate(["country"], start, end, 1000)
    if not rows: return pd.DataFrame(columns=["country","clicks","impressions"])
    return pd.DataFrame([{"country":r["keys"][0],"clicks":r["clicks"],"impressions":r["impressions"]} for r in rows])

# ── Compare queries for a page (New/Lost/Retained) ───────────────

def compare_queries(page_url, cs, ce, ps, pe):
    curr = fetch_gsc_queries_for_page(page_url, cs, ce)
    prev = fetch_gsc_queries_for_page(page_url, ps, pe)
    cm = {r["query"]: r.to_dict() for _, r in curr.iterrows()} if not curr.empty else {}
    pm = {r["query"]: r.to_dict() for _, r in prev.iterrows()} if not prev.empty else {}
    result = []
    for q in set(cm)|set(pm):
        c, p = cm.get(q), pm.get(q)
        status = "New" if p is None else ("Lost" if c is None else "Retained")
        cc, pc = (c["clicks"] if c else 0), (p["clicks"] if p else 0)
        ci, pi = (c["impressions"] if c else 0), (p["impressions"] if p else 0)
        cp_, pp_ = (c["position"] if c else None), (p["position"] if p else None)
        pd_ = round(cp_-pp_,1) if (cp_ is not None and pp_ is not None) else None
        result.append({"query":q,"status":status,"clicks_curr":cc,"clicks_prev":pc,
                       "clicks_change":cc-pc,"impr_curr":ci,"impr_prev":pi,"impr_change":ci-pi,
                       "pos_curr":cp_,"pos_prev":pp_,"pos_change":pd_})
    if not result: return pd.DataFrame()
    df = pd.DataFrame(result)
    so = {"Lost":0,"Retained":1,"New":2}
    df["_s"] = df["status"].map(so)
    # Ties broken by impressions change, then query text: same data -> same order every time.
    return (df.sort_values(["_s","clicks_change","impr_change","query"], ascending=[True,True,True,True],
                           kind="mergesort").drop(columns=["_s"]).reset_index(drop=True))
