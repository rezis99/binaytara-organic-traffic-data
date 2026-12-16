"""
Binaytara SEO Monitor — monthly Search Console archive in the Google Sheet.

Google Search Console deletes data older than 16 months. Once a month is complete,
collector.py copies it into the Sheet so it can be analysed later, in the Sheet itself
or after downloading it (the dashboard does not need these tabs):

  gsc_monthly_site       month x device (+ "All devices"): clicks, impressions, CTR, position,
                         clicks/impressions from Google AI answers, days with data, notes
  gsc_monthly_pages      month x page: section, template, clicks, impressions, CTR, position,
                         AI-answer clicks/impressions (every page Google reports)
  gsc_monthly_queries    month x query: branded or not, clicks, impressions, CTR, position
                         (queries with 1+ click or 10+ impressions; Google hides rare queries)
  gsc_monthly_countries  month x country
  README                 what every tab and column means

One row = one month, so totals for a quarter or year are sums of clicks/impressions; CTR and
position must be re-weighted (see README). A month is written once: the "All devices" row in
gsc_monthly_site is written last and marks the month as done. If a run stops half way, the
next run removes that month's partial rows before writing it again.
"""
from datetime import date, timedelta

import pandas as pd

from config import GSC_LOGGING_ISSUE, AI_DATA_START, DATA_LAG_DAYS

SITE, PAGES, QUERIES, COUNTRIES = ("gsc_monthly_site", "gsc_monthly_pages",
                                   "gsc_monthly_queries", "gsc_monthly_countries")
QUERY_MIN_IMPRESSIONS = 10
ROW_LIMIT = 25000

README = [
    ["Tab", "What it holds", "Columns"],
    ["gsc_monthly_site", "Google Search totals per month, for all devices and per device. Search Console keeps only 16 months; this tab keeps them forever.",
     "month (YYYY-MM), device, days_with_data, clicks, impressions, ctr (0-1), position (average, 1 = top), ai_clicks / ai_impressions (Google AI Overviews + AI Mode, from " + AI_DATA_START + "), note, archived_at_utc"],
    ["gsc_monthly_pages", "Every page Google reported in that month.",
     "month, page (full URL), host (binaytara.org or a subdomain such as education.binaytara.org), section, template (both only for binaytara.org pages), clicks, impressions, ctr, position, ai_clicks, ai_impressions"],
    ["gsc_monthly_queries", f"Search queries with at least 1 click or {QUERY_MIN_IMPRESSIONS} impressions in the month (Google hides rare queries, so these do not add up to the site total).",
     "month, query, branded (Yes/No), clicks, impressions, ctr, position"],
    ["gsc_monthly_countries", "Totals per country (3-letter code).", "month, country, clicks, impressions, ctr, position"],
    ["", "", ""],
    ["How to combine months", "Add up clicks and impressions. CTR = total clicks / total impressions. Position = sum(position x impressions) / total impressions.", ""],
    ["Data caveat", f"Impressions, CTR and position are unreliable from {GSC_LOGGING_ISSUE[0]} to {GSC_LOGGING_ISSUE[1]} (a Google logging issue); clicks are fine. Affected months say so in the note column.", ""],
    ["Clarity / Bing tabs", "clarity_* tabs: Microsoft Clarity UX data per collection (about 24 h each, UTC). bing_* tabs: Bing Webmaster data (daily, or weekly for pages/queries).", ""],
    ["_app_cache (hidden)", "Saved copies of Google answers so the dashboard opens quickly after a restart. Not for analysis; it empties itself when it reaches about 20 MB.", ""],
    ["Editing", "Do not edit, sort or rename these tabs: the dashboard and the collector read them by column name. Copy data to another file to work on it.", ""],
]


def _months_between(first, last):
    m = date(first.year, first.month, 1)
    while m <= last:
        yield m
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)


def _month_end(m):
    return date(m.year + (m.month == 12), m.month % 12 + 1, 1) - timedelta(days=1)


def last_complete_month(today=None):
    """Newest month whose last day is old enough for final Search Console data."""
    today = today or date.today()
    ready = today - timedelta(days=DATA_LAG_DAYS + 1)
    m = date(ready.year, ready.month, 1)
    return m if _month_end(m) <= ready else date(m.year - (m.month == 1), (m.month - 2) % 12 + 1, 1)


def _rows(dims, start, end, extra=None):
    """Straight from Google (not via the answer store: archive answers are big and used once)."""
    from data.gsc import _query_api
    out, start_row = [], 0
    while True:
        body = {"startDate": start, "endDate": end, "dimensions": dims, "rowLimit": ROW_LIMIT, "startRow": start_row}
        if extra:
            body.update(extra)
        rows = _query_api(body)
        out.extend(rows)
        if len(rows) < ROW_LIMIT:
            return out
        start_row += ROW_LIMIT


def _frame(rows, names, position=True):
    out = []
    for r in rows:
        d = dict(zip(names, r.get("keys", [])))
        d.update(clicks=r["clicks"], impressions=r["impressions"], ctr=round(r.get("ctr", 0), 4))
        if position:
            d["position"] = round(r.get("position", 0), 2)
        out.append(d)
    return pd.DataFrame(out)


def _note(m, first_day):
    notes = []
    s, e = str(m), str(_month_end(m))
    if s <= GSC_LOGGING_ISSUE[1] and e >= GSC_LOGGING_ISSUE[0]:
        notes.append(f"Impressions/CTR/position unreliable ({GSC_LOGGING_ISSUE[0]} to {GSC_LOGGING_ISSUE[1]}, Google logging issue); clicks OK")
    if first_day > m:
        notes.append(f"Partial month: Search Console data starts {first_day}")
    if e < AI_DATA_START:
        notes.append("No AI-answer data before " + AI_DATA_START)
    return "; ".join(notes)


def build_month(m, first_day):
    """All archive rows for month m (a date on the 1st), as {tab: DataFrame}."""
    from data.processing import classify_section, classify_template, normalize_path, is_branded
    s, e = str(max(m, first_day)), str(_month_end(m))
    ai = {"scope": "generativeAi"}
    has_ai = e >= AI_DATA_START
    tag = m.strftime("%Y-%m")

    days = len(_rows(["date"], s, e))
    site = _frame(_rows(["device"], s, e), ["device"])
    total = _frame(_rows([], s, e), [])
    if total.empty:
        total = pd.DataFrame([{"clicks": 0, "impressions": 0, "ctr": 0, "position": 0}])
    total.insert(0, "device", "All devices")
    if has_ai:
        aid = _frame(_rows(["device"], s, e, ai), ["device"], position=False)
        ait = _frame(_rows([], s, e, ai), [], position=False)
        aid = pd.concat([aid, ait.assign(device="All devices")], ignore_index=True)
        aid = aid.rename(columns={"clicks": "ai_clicks", "impressions": "ai_impressions"})[["device", "ai_clicks", "ai_impressions"]]
    else:
        aid = pd.DataFrame(columns=["device", "ai_clicks", "ai_impressions"])
    site = pd.concat([site, total], ignore_index=True).merge(aid, on="device", how="left")
    site.insert(0, "month", tag)
    site.insert(2, "days_with_data", days)
    site["note"] = _note(m, first_day)

    pages = _frame(_rows(["page"], s, e), ["page"])
    if not pages.empty:
        if has_ai:
            ap = _frame(_rows(["page"], s, e, ai), ["page"], position=False)
            if not ap.empty:
                ap = ap.rename(columns={"clicks": "ai_clicks", "impressions": "ai_impressions"})[["page", "ai_clicks", "ai_impressions"]]
                pages = pages.merge(ap, on="page", how="left")
        for c in ("ai_clicks", "ai_impressions"):
            if c not in pages:
                pages[c] = None
        paths = pages["page"].map(normalize_path)
        host = pages["page"].str.extract(r"^https?://([^/]+)", expand=False).fillna("")
        main = host.isin(["binaytara.org", "www.binaytara.org"])
        pages.insert(1, "host", host)
        pages.insert(2, "section", paths.map(classify_section).where(main, "Other subdomain"))
        pages.insert(3, "template", paths.map(classify_template).where(main, "Other subdomain"))
        pages = pages.sort_values("clicks", ascending=False)
        pages.insert(0, "month", tag)

    q = _frame(_rows(["query"], s, e), ["query"])
    if not q.empty:
        q = q[(q["clicks"] >= 1) | (q["impressions"] >= QUERY_MIN_IMPRESSIONS)].copy()
        q.insert(1, "branded", q["query"].map(lambda x: "Yes" if is_branded(x) else "No"))
        q = q.sort_values(["clicks", "impressions"], ascending=False)
        q.insert(0, "month", tag)

    c = _frame(_rows(["country"], s, e), ["country"])
    if not c.empty:
        c = c.sort_values("clicks", ascending=False)
        c.insert(0, "month", tag)
    return {PAGES: pages, QUERIES: q, COUNTRIES: c, SITE: site}


def archive(max_months=24, now_utc=""):
    """Write every complete month that is still in Search Console but not yet in the Sheet."""
    from data import sheets
    from data.gsc import _query_api
    if not sheets.configured():
        return "GSC archive: not configured (needs data_sheet_id)"
    last = last_complete_month()
    done = set(sheets.read_column(SITE, "month", where=("device", "All devices")))
    if last.strftime("%Y-%m") in done:
        return "GSC archive: up to date"

    span = _query_api({"startDate": str(date.today() - timedelta(days=500)),
                       "endDate": str(_month_end(last)), "dimensions": ["date"], "rowLimit": 1000})
    if not span:
        return "GSC archive: no Search Console data"
    first_day = date.fromisoformat(min(r["keys"][0] for r in span))
    todo = [m for m in _months_between(first_day, last) if m.strftime("%Y-%m") not in done][:max_months]

    # Remove rows of months a previous run started but did not finish.
    for tab in (PAGES, QUERIES, COUNTRIES, SITE):
        present = set(sheets.read_column(tab, "month"))
        stale = present - done
        if stale:
            df = sheets.read_tab(tab)
            sheets.replace_tab(tab, df[~df["month"].astype(str).isin(stale)])

    written = []
    for m in todo:
        tabs = build_month(m, first_day)
        tabs[SITE]["archived_at_utc"] = now_utc
        for tab in (PAGES, QUERIES, COUNTRIES, SITE):      # SITE last = month done
            sheets.append_rows(tab, tabs[tab])
        written.append(f"{m:%Y-%m} ({len(tabs[PAGES])} pages, {len(tabs[QUERIES])} queries)")
    sheets.replace_tab("README", pd.DataFrame(README[1:], columns=README[0]))
    return "GSC archive: saved " + ", ".join(written)
