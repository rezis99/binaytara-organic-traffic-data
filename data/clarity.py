"""
Binaytara SEO Monitor — Microsoft Clarity (Data Export API).

GET https://www.clarity.ms/export-data/api/v1/project-live-insights?numOfDays=1|2|3&dimension1..3
Header: Authorization: Bearer <token>. Token = secret `clarity_api_token` (env CLARITY_API_TOKEN),
created by a Clarity project admin (Settings > Data Export).
Limits: 10 calls per project per day; only the last 24/48/72 hours (UTC, counted back
from the moment of the call); 1,000 rows per call, no paging; up to 3 dimensions.

Because nothing older than 3 days can be fetched, collector.py saves every result in the
Google Sheet. This module fetches, flattens and aggregates; it never decides when to call.

Response: a list of metric blocks, e.g.
  {"metricName": "Traffic", "information": [{"totalSessionCount": "9554", "OS": "Other", ...}]}
Each block's rows carry the requested dimension values as keys. Rows are flattened into one
wide row per dimension combination with friendly column names (see _FIELD_MAP); fields
not in the map are kept as <metric>_<field> so nothing Clarity sends is lost.
"""
import json
import math
import re
import urllib.parse
import urllib.request

import pandas as pd

from auth import get_secret

API = "https://www.clarity.ms/export-data/api/v1/project-live-insights"


def token():
    return get_secret("clarity_api_token")


def configured():
    return bool(token())


class ClarityError(Exception):
    pass


def fetch(dims, num_days):
    """One API call (counts against the 10/day quota). Returns the raw JSON list."""
    params = {"numOfDays": str(int(num_days))}
    for i, d in enumerate(dims, 1):
        params[f"dimension{i}"] = d
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(params), headers={
        "Authorization": f"Bearer {token()}", "Content-Type": "application/json",
        "User-Agent": "binaytara-seo-monitor"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        msg = {401: "token missing, wrong or expired", 403: "token not allowed for this project",
               400: "bad request parameters", 429: "daily limit of 10 calls reached"}.get(e.code, e.reason)
        raise ClarityError(f"Clarity API {e.code}: {msg}") from None


# metric block name (lowercased, no spaces) -> {field (lowercased): column}
_FIELD_MAP = {
    "traffic": {"totalsessioncount": "traffic_sessions", "totalbotsessioncount": "bot_sessions",
                "distantusercount": "users", "distinctusercount": "users",
                "pagespersessionpercentage": "pages_per_session"},
    "scrolldepth": {"averagescrolldepth": "scroll_depth"},
    "engagementtime": {"totaltime": "total_time", "activetime": "active_time"},
}
# "sessions with this problem" metrics -> short column prefix
_ISSUES = {"deadclickcount": "dead_click", "rageclickcount": "rage_click", "quickbackclick": "quickback",
           "excessivescroll": "excessive_scroll", "scripterrorcount": "script_error",
           "errorclickcount": "error_click"}
ISSUE_LABELS = {"rage_click": "Rage clicks", "dead_click": "Dead clicks", "quickback": "Quick backs",
                "excessive_scroll": "Excessive scrolling", "script_error": "Script errors",
                "error_click": "Error clicks"}


def _num(v):
    try:
        f = float(str(v).replace(",", ""))
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def flatten(raw, dims):
    """Raw response -> one wide DataFrame row per combination of `dims` values."""
    want = {_norm(d): d for d in dims}
    rows = {}
    for block in raw or []:
        metric = _norm(block.get("metricName", ""))
        for info in block.get("information") or []:
            key_vals, fields = {}, {}
            for k, v in info.items():
                nk = _norm(k)
                if nk in want:
                    key_vals[want[nk]] = "" if v is None else str(v)
                else:
                    fields[nk] = (k, v)
            if len(key_vals) != len(dims):
                continue                    # block not broken down by our dims (e.g. PopularPages)
            key = tuple(key_vals[d] for d in dims)
            row = rows.setdefault(key, dict(zip(dims, key)))
            for nk, (k, v) in fields.items():
                n = _num(v)
                if n is None:
                    continue
                if metric in _FIELD_MAP and nk in _FIELD_MAP[metric]:
                    row[_FIELD_MAP[metric][nk]] = n
                elif metric in _ISSUES and nk == "sessionswithmetricpercentage":
                    row[_ISSUES[metric] + "_pct"] = n
                elif metric in _ISSUES and nk == "sessionscount":
                    row[_ISSUES[metric] + "_sessions_base"] = n
                elif metric in _ISSUES:
                    pass                    # subTotal, pagesViews, ...WithoutMetric: not needed
                else:
                    row[f"{metric}_{nk}"] = n
    df = pd.DataFrame(list(rows.values()))
    if df.empty:
        return df
    # Sessions: Clarity's "Traffic" block is often cut at 1,000 rows (it also lists bot-only
    # rows with 0 sessions), while the problem-metric blocks list every page with its session
    # count (checked on live data: identical where both exist). Use those counts first.
    base_cols = [c for c in df.columns if c.endswith("_sessions_base")]
    sess = df[base_cols].max(axis=1) if base_cols else pd.Series(float("nan"), index=df.index)
    if "traffic_sessions" in df.columns:
        sess = sess.fillna(df["traffic_sessions"])
    df["sessions"] = sess
    df = df.drop(columns=base_cols + [c for c in ["traffic_sessions"] if c in df.columns])
    df = df[df["sessions"].fillna(0) > 0]
    return df.sort_values("sessions", ascending=False).reset_index(drop=True)


def truncated_blocks(raw, limit=1000):
    """Metric blocks that hit the API's 1,000-row cap (rows beyond it are lost). 'Traffic'
    is left out: it is padded with 0-session bot rows and sessions come from other blocks."""
    return [b.get("metricName") for b in raw or []
            if len(b.get("information") or []) >= limit and _norm(b.get("metricName")) != "traffic"]


def add_page_labels(df, url_col="URL"):
    """Add path, section and template columns for rows that have a URL."""
    from data.processing import normalize_path, classify_section, classify_template
    if df.empty or url_col not in df.columns:
        return df
    df = df.copy()
    df["path"] = df[url_col].map(normalize_path)
    df["section"] = df["path"].map(classify_section)
    df["template"] = df["path"].map(classify_template)
    return df


# ── Aggregation (sessions-weighted) ─────────────────────────────────────────

RATE_COLS = ["scroll_depth", "active_time", "total_time", "pages_per_session"]


def issue_cols(df):
    return [c for c in df.columns if c.endswith("_pct") and c[:-4] in ISSUE_LABELS]


def aggregate(df, by):
    """Group rows (e.g. by template + device), summing sessions and averaging every
    rate / percentage weighted by sessions, so big pages count more than tiny ones."""
    if df.empty or "sessions" not in df.columns:
        return pd.DataFrame()
    df = df.copy()
    df["sessions"] = pd.to_numeric(df["sessions"], errors="coerce").fillna(0)
    wcols = [c for c in RATE_COLS + issue_cols(df) if c in df.columns]
    for c in wcols:
        df[c] = pd.to_numeric(df[c], errors="coerce")
        df[c + "__w"] = df[c] * df["sessions"]
        df[c + "__s"] = df["sessions"].where(df[c].notna(), 0)
    agg = {"sessions": "sum"}
    for c in ["bot_sessions", "users"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
            agg[c] = "sum"
    for c in wcols:
        agg[c + "__w"] = "sum"
        agg[c + "__s"] = "sum"
    g = df.groupby(by, as_index=False, dropna=False).agg(agg)
    for c in wcols:
        g[c] = (g[c + "__w"] / g[c + "__s"]).where(g[c + "__s"] > 0)
        g = g.drop(columns=[c + "__w", c + "__s"])
    return g.sort_values("sessions", ascending=False).reset_index(drop=True)


def wilson(p_pct, n, z=1.96):
    """95% Wilson interval (in %) for a share of p_pct% out of n sessions."""
    if n is None or n <= 0 or p_pct is None or not math.isfinite(p_pct):
        return (None, None)
    p = min(max(p_pct / 100.0, 0.0), 1.0)
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h) * 100, min(1.0, c + h) * 100)


def flag_issues(g, baseline, min_sessions):
    """For each issue column, mark a group 'worse' only when its 95% interval lies entirely
    above the site-wide rate and it has at least `min_sessions` sessions. This keeps small
    samples from triggering wrong decisions."""
    g = g.copy()
    flags = []
    for _, r in g.iterrows():
        f = []
        if r["sessions"] >= min_sessions:
            for c in issue_cols(g):
                base = baseline.get(c)
                if base is None or pd.isna(r[c]):
                    continue
                lo, _ = wilson(r[c], r["sessions"])
                if lo is not None and lo > base:
                    f.append(f"{ISSUE_LABELS[c[:-4]]} {r[c]:.1f}% vs {base:.1f}%")
        flags.append("; ".join(f) if r["sessions"] >= min_sessions else "not enough data")
    g["issues"] = flags
    return g
