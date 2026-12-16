"""
Binaytara SEO Monitor — Bing Webmaster Tools data.

Live API (JSON): https://ssl.bing.com/webmaster/api.svc/json/<Method>?apikey=...&siteUrl=...
The API key is the secret `bing_api_key` (env BING_API_KEY).

What Bing returns (checked on binaytara.org, Dec 2026):
- GetRankAndTrafficStats: clicks + impressions per DAY, about the last 8 months.
- GetQueryStats / GetPageStats: one row per query / page per WEEK, top ~100 per week,
  with clicks, impressions, average click and impression position. Each row's date
  is the LAST day of its week (a Friday): the week labelled 11 Dec covers 5-11 Dec.
- GetCrawlStats: crawled pages, status codes, pages in index, per day (~6 months).
No device, country or date-range parameters exist: every call returns all history,
which is why collector.py keeps a copy in the Google Sheet.
"""
import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from auth import get_secret
from config import BING_SITE_URL, CACHE_TTL_MAIN
from utils import retry_on_ssl

API = "https://ssl.bing.com/webmaster/api.svc/json/"


def api_key():
    return get_secret("bing_api_key")


def configured():
    return bool(api_key())


@retry_on_ssl(max_retries=3, delay=2.0)
def _call(method, **params):
    q = urllib.parse.urlencode({"apikey": api_key(), "siteUrl": BING_SITE_URL, **params})
    req = urllib.request.Request(API + method + "?" + q, headers={"User-Agent": "binaytara-seo-monitor"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r).get("d") or []


def _date(s):
    """'/Date(1776988800000)/' -> Timestamp (UTC date)."""
    m = re.search(r"-?\d+", str(s))
    if not m:
        return pd.NaT
    return pd.Timestamp(datetime.fromtimestamp(int(m.group()) / 1000, tz=timezone.utc).date())


def fetch_daily_live():
    rows = _call("GetRankAndTrafficStats")
    df = pd.DataFrame([{"date": _date(r["Date"]), "clicks": int(r.get("Clicks", 0)),
                        "impressions": int(r.get("Impressions", 0))} for r in rows])
    return df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True) if not df.empty else \
        pd.DataFrame(columns=["date", "clicks", "impressions"])


def _weekly(method, key_name):
    rows = _call(method)
    df = pd.DataFrame([{"week_end": _date(r["Date"]), key_name: r.get("Query", ""),
                        "clicks": int(r.get("Clicks", 0)), "impressions": int(r.get("Impressions", 0)),
                        "avg_click_position": float(r.get("AvgClickPosition", 0) or 0),
                        "avg_impression_position": float(r.get("AvgImpressionPosition", 0) or 0)}
                       for r in rows])
    if df.empty:
        return pd.DataFrame(columns=["week_end", key_name, "clicks", "impressions",
                                     "avg_click_position", "avg_impression_position"])
    return df.dropna(subset=["week_end"]).sort_values(["week_end", "clicks"], ascending=[True, False]) \
             .reset_index(drop=True)


def fetch_queries_live():
    return _weekly("GetQueryStats", "query")


def fetch_pages_live():
    return _weekly("GetPageStats", "page")


def fetch_crawl_live():
    rows = _call("GetCrawlStats")
    out = []
    for r in rows:
        d = {"date": _date(r["Date"])}
        for k in ["CrawledPages", "InIndex", "InLinks", "CrawlErrors", "Code2xx", "Code301", "Code302",
                  "Code4xx", "Code5xx", "BlockedByRobotsTxt", "ConnectionTimeout", "DnsFailures",
                  "ContainsMalware", "AllOtherCodes"]:
            d[re.sub(r"(?<!^)(?=[A-Z])", "_", k).lower()] = int(r.get(k, 0) or 0)
        out.append(d)
    df = pd.DataFrame(out)
    return df.sort_values("date").reset_index(drop=True) if not df.empty else df


# ── History = Google Sheet copy + live API (live wins on overlap) ──────────

TABS = {"daily": ("bing_daily", ["date"]),
        "queries": ("bing_queries", ["week_end", "query"]),
        "pages": ("bing_pages", ["week_end", "page"]),
        "crawl": ("bing_crawl", ["date"])}
_LIVE = {"daily": fetch_daily_live, "queries": fetch_queries_live,
         "pages": fetch_pages_live, "crawl": fetch_crawl_live}


def merge(old, new, keys):
    """Union of stored and fresh rows; the fresh row wins when keys match."""
    frames = [f for f in (old, new) if f is not None and not f.empty]
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    date_col = keys[0]
    df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
    df = df.dropna(subset=[date_col])
    return df.drop_duplicates(subset=keys, keep="last").sort_values(keys).reset_index(drop=True)


@st.cache_data(ttl=CACHE_TTL_MAIN, max_entries=4, show_spinner=False)
def load(kind):
    """Full history for one kind ('daily', 'queries', 'pages', 'crawl')."""
    from data import sheets
    tab, keys = TABS[kind]
    old = pd.DataFrame()
    if sheets.configured():
        try:
            old = sheets.read_tab(tab)
        except Exception:
            old = pd.DataFrame()
    new = _LIVE[kind]() if configured() else pd.DataFrame()
    if not old.empty and not new.empty:
        # Dates already saved come from the Sheet only. Bing's API returns a slightly different
        # top-100 per week on each call, so mixing live rows into saved weeks would make the
        # same week show different numbers from one page load to the next.
        saved = set(pd.to_datetime(old[keys[0]], errors="coerce").dropna().dt.normalize())
        live_dates = pd.to_datetime(new[keys[0]], errors="coerce").dt.normalize()
        new = new[~live_dates.isin(saved)]
    df = merge(old, new, keys)
    for c in df.columns:
        if c not in keys and c not in ("query", "page"):
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    return df
