"""
Binaytara SEO Monitor — collector for Microsoft Clarity and Bing history.

Saves into the Google Sheet (secret data_sheet_id):
  Clarity, every CLARITY_COLLECT_EVERY_DAYS days (Clarity forgets anything older than 3 days):
    clarity_runs              one row per collection (period, calls, rows, status)
    clarity_template_device   page templates x device, built from ALL page rows
    clarity_url               pages (5+ sessions)
    clarity_channel_device    channel x device
    clarity_source_device     traffic source x device (shows ChatGPT, Copilot, Bing ...)
  Bing, at most once a day (Bing keeps ~8 months; the Sheet keeps it forever):
    bing_daily, bing_queries, bing_pages, bing_crawl, bing_runs
  Search Console, once per complete month (Google keeps 16 months), for analysis outside
  the dashboard: gsc_monthly_site, gsc_monthly_pages, gsc_monthly_queries,
  gsc_monthly_countries, README (see data/gsc_archive.py)

Collection periods never overlap, so nothing is counted twice: each Clarity call asks
for the whole days since the last collection (1-3). If more than 3 days passed, the
missing hours are lost and the run is marked with the gap.

Who runs it:
  - GitHub Actions, daily (.github/workflows/collect.yml): `python collector.py`
  - the dashboard itself, in the background, whenever someone opens it and a run is due
    (a safety net if the scheduled job is not set up or fails)
Both use the same "is it due?" check in the Sheet, so running both is safe.
"""
import math
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pandas as pd

from config import (CLARITY_COLLECT_EVERY_DAYS, CLARITY_MAX_DAYS, CLARITY_QUERIES)

PAGE_ROW_MIN_SESSIONS = 5
MAX_CALLS_PER_DAY = 8          # Clarity allows 10; keep 2 for manual checks
BING_EVERY_HOURS = 20

_lock = threading.Lock()
_last_check = [0.0]


def _now():
    return datetime.now(timezone.utc)


def _ts(x):
    t = pd.to_datetime(x, utc=True, errors="coerce")
    return None if pd.isna(t) else t.to_pydatetime()


def _fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


# ── Clarity ────────────────────────────────────────────────────────────────

def clarity_status(runs=None):
    """(due: bool, num_days: int, hours_since_last_end: float|None, calls_today: int, gap_hours)."""
    from data import sheets
    if runs is None:
        runs = sheets.read_tab("clarity_runs")
    now = _now()
    calls_today = 0
    last_end = None
    if not runs.empty:
        runs = runs.copy()
        runs["_collected"] = runs["collected_at_utc"].map(_ts)
        today = now.date()
        calls_today = int(pd.to_numeric(
            runs.loc[runs["_collected"].map(lambda d: d is not None and d.date() == today), "calls"],
            errors="coerce").fillna(0).sum())
        ok = runs[runs["status"].astype(str).str.startswith(("ok", "partial"))]
        if not ok.empty:
            last_end = max(d for d in ok["period_end_utc"].map(_ts) if d is not None)
    if last_end is None:
        return True, 1, None, calls_today, 0.0   # first run: 1 day stays under the 1,000-row cap
    hours = (now - last_end).total_seconds() / 3600
    # 2 h of slack: the daily GitHub job does not start at exactly the same minute each day.
    # Rounding may overlap the previous window by up to ~2 h (negligible) but avoids losing a day.
    due = hours >= CLARITY_COLLECT_EVERY_DAYS * 24 - 2
    num_days = max(1, min(CLARITY_MAX_DAYS, round(hours / 24)))
    gap = max(0.0, hours - CLARITY_MAX_DAYS * 24)
    return due, num_days, hours, calls_today, gap


def collect_clarity(force=False, source="app"):
    """Collect Clarity if due. Returns a short text summary."""
    from data import sheets, clarity
    if not (clarity.configured() and sheets.configured()):
        return "Clarity: not configured (needs clarity_api_token and data_sheet_id)"
    runs = sheets.read_tab("clarity_runs")
    due, num_days, hours, calls_today, gap = clarity_status(runs)
    if not due and not force:
        return f"Clarity: not due ({hours:.0f} h since last collection)"
    if calls_today + len(CLARITY_QUERIES) > MAX_CALLS_PER_DAY:
        return f"Clarity: skipped, {calls_today} calls already used today (UTC)"
    if force and hours is not None and hours < 20:
        return "Clarity: last collection was under 24 h ago; collecting again would double-count"

    now = _now()
    run_id = now.strftime("%Y%m%d%H%M") + "-" + uuid.uuid4().hex[:4]
    p_start, p_end = now - timedelta(days=num_days), now
    stamp = {"run_id": run_id, "period_start_utc": _fmt(p_start), "period_end_utc": _fmt(p_end),
             "num_days": num_days}
    results, errors, calls, cut = {}, [], 0, []
    for name, dims in CLARITY_QUERIES.items():
        try:
            calls += 1
            raw = clarity.fetch(dims, num_days)
            cut += [f"{name}:{m}" for m in clarity.truncated_blocks(raw)]
            df = clarity.flatten(raw, dims)
            results[name] = df
        except Exception as e:
            errors.append(f"{name}: {e}")
            if "429" in str(e) or "401" in str(e) or "403" in str(e):
                break

    written = 0

    def _save(tab, df):
        nonlocal written
        if df is None or df.empty:
            return
        df = df.copy()
        for k, v in reversed(list(stamp.items())):
            df.insert(0, k, v)
        written += sheets.append_rows(tab, df)

    url = clarity.add_page_labels(results.get("url", pd.DataFrame()))
    urld = clarity.add_page_labels(results.get("url_device", pd.DataFrame()))
    # template x device from ALL rows (before the small-page cut), plus "All devices" totals
    tmpl = []
    if not urld.empty:
        tmpl.append(clarity.aggregate(urld, ["template", "section", "Device"]))
    if not url.empty:
        t = clarity.aggregate(url, ["template", "section"])
        t["Device"] = "All devices"
        tmpl.append(t)
    if tmpl:
        _save("clarity_template_device", pd.concat(tmpl, ignore_index=True))
    if not url.empty:
        _save("clarity_url", url[url["sessions"] >= PAGE_ROW_MIN_SESSIONS])
    _save("clarity_channel_device", results.get("channel_device"))
    _save("clarity_source_device", results.get("source_device"))

    status = "ok" if not errors else ("partial" if results else "failed")
    sessions = int(url["sessions"].sum()) if not url.empty and "sessions" in url.columns else 0
    sheets.append_rows("clarity_runs", pd.DataFrame([{
        "collected_at_utc": _fmt(now), **stamp, "calls": calls, "rows_written": written,
        "sessions": sessions, "gap_hours_before": round(gap, 1), "status": status,
        "errors": " | ".join(errors)[:500], "hit_1000_row_cap": ", ".join(cut)[:300],
        "source": source}]))
    return f"Clarity: {status}, {num_days} day(s), {written} rows, {calls} calls" + \
        (f", errors: {'; '.join(errors)}" if errors else "")


# ── Bing ───────────────────────────────────────────────────────────────────

def collect_bing(force=False, source="app"):
    from data import sheets, bing
    if not (bing.configured() and sheets.configured()):
        return "Bing: not configured (needs bing_api_key and data_sheet_id)"
    runs = sheets.read_tab("bing_runs")
    if not runs.empty and not force:
        last = max((d for d in runs["collected_at_utc"].map(_ts) if d is not None), default=None)
        if last and (_now() - last).total_seconds() < BING_EVERY_HOURS * 3600:
            return "Bing: not due"
    counts = {}
    for kind, (tab, keys) in bing.TABS.items():
        counts[kind] = _save_bing(sheets, bing, tab, keys, bing._LIVE[kind]())
    sheets.append_rows("bing_runs", pd.DataFrame([{
        "collected_at_utc": _fmt(_now()), **{f"{k}_rows": v for k, v in counts.items()}, "source": source}]))
    return "Bing: new rows " + ", ".join(f"{k} {v}" for k, v in counts.items())


BING_FINAL_DAYS = 3          # Bing still revises the newest days; store only older ones


def _norm_keys(df, keys):
    k = df[keys].copy()
    k[keys[0]] = pd.to_datetime(k[keys[0]], errors="coerce").dt.strftime("%Y-%m-%d")
    for c in keys[1:]:
        k[c] = k[c].astype(str)
    return k.apply(tuple, axis=1)


def _save_bing(sheets, bing, tab, keys, new):
    """Add only rows that are final and not yet in the tab (append, no rewrite). Rewrites
    the tab only when stored rows from the last 10 days differ from Bing's numbers (rows
    saved before they were final), using the safe replace."""
    if new is None or new.empty:
        return 0
    date_col = keys[0]
    new = new.copy()
    new[date_col] = pd.to_datetime(new[date_col], errors="coerce")
    cutoff = pd.Timestamp(_now().date()) - pd.Timedelta(days=BING_FINAL_DAYS)
    final = new[new[date_col] <= cutoff]
    old = sheets.read_tab(tab)
    if old.empty:
        return sheets.append_rows(tab, final.sort_values(keys))
    old_dates = pd.to_datetime(old[date_col], errors="coerce")
    stale = bool((old_dates > cutoff).any())
    recent = final[final[date_col] > cutoff - pd.Timedelta(days=10)]
    if not stale and not recent.empty:
        o = old.assign(_k=_norm_keys(old, keys)).set_index("_k")
        r = recent.assign(_k=_norm_keys(recent, keys)).set_index("_k")
        both = r.index.intersection(o.index)
        vals = [c for c in r.columns if c not in keys and c in o.columns]
        if len(both) and vals:
            a = r.loc[both, vals].apply(pd.to_numeric, errors="coerce").fillna(0).round(4)
            b = o.loc[both, vals].apply(pd.to_numeric, errors="coerce").fillna(0).round(4)
            stale = bool((a.values != b.values).any())
    if stale:
        merged = bing.merge(old[old_dates <= cutoff], final, keys)
        sheets.replace_tab(tab, merged)
        return len(merged)
    have = set(_norm_keys(old, keys))
    add = final[~_norm_keys(final, keys).isin(have)]
    return sheets.append_rows(tab, add.sort_values(keys)) if not add.empty else 0


# ── Search Console monthly archive ──────────────────────────────────────────

def collect_gsc_archive(force=False, source="app"):
    """Search Console deletes data after 16 months: copy each complete month into the Sheet
    (see data/gsc_archive.py). Does nothing until a new month is complete."""
    from data import gsc_archive
    return gsc_archive.archive(now_utc=_fmt(_now()))


# ── Entry points ───────────────────────────────────────────────────────────

def run(force=False, source="app"):
    if not _lock.acquire(blocking=False):
        return ["already running"]
    try:
        out = []
        for f in (collect_clarity, collect_bing, collect_gsc_archive):
            try:
                out.append(f(force=force, source=source))
            except Exception as e:
                out.append(f"{f.__name__}: error {e}")
        return out
    finally:
        _lock.release()


def run_in_background_if_due(min_interval_s=1800):
    """Called on every page load: checks at most every 30 min per app process, in a thread,
    so viewers never wait for it."""
    now = time.time()
    if now - _last_check[0] < min_interval_s:
        return
    _last_check[0] = now
    threading.Thread(target=run, kwargs={"source": "app"}, daemon=True).start()


if __name__ == "__main__":
    for line in run(force="--force" in sys.argv, source="github-actions" if "--ci" in sys.argv else "manual"):
        print(line)
