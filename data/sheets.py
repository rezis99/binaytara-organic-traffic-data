"""
Binaytara SEO Monitor — Google Sheet storage for Bing + Clarity history.

Clarity's API only returns the last 1-3 days and Bing keeps about 8 months, so
the collector (collector.py) saves both into one Google Sheet that the service
account can edit. Each kind of data has its own tab; the first row is the header.

The Sheet ID comes from the secret `data_sheet_id` (env DATA_SHEET_ID). It is
kept out of the repo because the repo is public.
"""
import time

import pandas as pd
from auth import sheets_service, get_secret
from utils import retry_on_ssl

CHUNK_ROWS = 5000    # rows per write request


def sheet_id():
    return get_secret("data_sheet_id")


def configured():
    return bool(sheet_id())


@retry_on_ssl(max_retries=3, delay=2.0)
def _tabs():
    meta = sheets_service().spreadsheets().get(spreadsheetId=sheet_id(), fields="sheets.properties").execute()
    return {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}


def _ensure_tab(name, ncols=None):
    """Create the tab if missing. New tabs get only as many columns as needed: a Sheet holds
    at most 10 million cells, counting empty grid columns too."""
    meta = _exec(sheets_service().spreadsheets().get(
        spreadsheetId=sheet_id(), fields="sheets.properties(title,sheetId,gridProperties.columnCount)"))
    tabs = {s["properties"]["title"]: s["properties"] for s in meta.get("sheets", [])}
    if name not in tabs:
        props = {"title": name}
        props["gridProperties"] = {"rowCount": 2}     # appends add rows as needed
        if ncols:
            props["gridProperties"]["columnCount"] = max(1, ncols)
        _exec(sheets_service().spreadsheets().batchUpdate(
            spreadsheetId=sheet_id(), body={"requests": [{"addSheet": {"properties": props}}]}))
    elif ncols and tabs[name].get("gridProperties", {}).get("columnCount") != ncols:
        _set_columns(tabs[name]["sheetId"], ncols)


def _set_columns(gid, ncols):
    """Make the tab exactly ncols columns wide (data never goes past the header)."""
    _exec(sheets_service().spreadsheets().batchUpdate(spreadsheetId=sheet_id(), body={"requests": [{
        "updateSheetProperties": {"properties": {"sheetId": gid, "gridProperties": {"columnCount": max(1, ncols)}},
                                  "fields": "gridProperties.columnCount"}}]}))


def _col_letter(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


@retry_on_ssl(max_retries=3, delay=2.0)
def _exec(request):
    """Run one API request, retrying network errors (one chunk at a time, so a retry never
    writes rows twice) and waiting when Google's per-minute quota is used up (HTTP 429)."""
    for attempt in range(6):
        try:
            return request.execute()
        except Exception as e:
            if getattr(getattr(e, "resp", None), "status", None) == 429 and attempt < 5:
                time.sleep(20 * (attempt + 1))
                continue
            raise


def _clean(df):
    """DataFrame -> list of rows the Sheets API accepts (no NaN, no numpy types)."""
    out = []
    for row in df.itertuples(index=False):
        vals = []
        for v in row:
            if v is None or (isinstance(v, float) and v != v):
                vals.append("")
            elif hasattr(v, "item"):          # numpy scalar
                vals.append(v.item())
            elif isinstance(v, pd.Timestamp):
                vals.append(v.strftime("%Y-%m-%d %H:%M:%S") if (v.hour or v.minute) else v.strftime("%Y-%m-%d"))
            else:
                vals.append(v)
        out.append(vals)
    return out


@retry_on_ssl(max_retries=3, delay=2.0)
def read_tab(name):
    """Whole tab as a DataFrame (empty if the tab does not exist). Numbers come back as numbers."""
    if name not in _tabs():
        return pd.DataFrame()
    res = sheets_service().spreadsheets().values().get(
        spreadsheetId=sheet_id(), range=f"'{name}'", valueRenderOption="UNFORMATTED_VALUE").execute()
    vals = res.get("values", [])
    if len(vals) < 1:
        return pd.DataFrame()
    header, rows = vals[0], vals[1:]
    rows = [r + [""] * (len(header) - len(r)) for r in rows]
    return pd.DataFrame(rows, columns=header)


@retry_on_ssl(max_retries=3, delay=2.0)
def read_column(name, col, where=None):
    """Values of one column (fast for big tabs). where=(other_col, value) keeps matching rows only."""
    if name not in _tabs():
        return []
    svc = sheets_service().spreadsheets().values()
    head = svc.get(spreadsheetId=sheet_id(), range=f"'{name}'!1:1").execute().get("values", [[]])
    head = head[0] if head else []
    if col not in head or (where and where[0] not in head):
        return []
    wanted = [head.index(col)] + ([head.index(where[0])] if where else [])
    ranges = [f"'{name}'!{_col_letter(i)}2:{_col_letter(i)}" for i in wanted]
    res = svc.batchGet(spreadsheetId=sheet_id(), ranges=ranges, valueRenderOption="UNFORMATTED_VALUE").execute()
    cols = [[(r[0] if r else "") for r in vr.get("values", [])] for vr in res.get("valueRanges", [])]
    vals = cols[0]
    if where:
        other = cols[1] + [""] * (len(vals) - len(cols[1]))
        vals = [v for v, o in zip(vals, other) if str(o) == str(where[1])]
    return [str(v) for v in vals if v != ""]


def append_rows(name, df):
    """Append df to the tab, creating it (with df's header) if needed."""
    if df is None or df.empty:
        return 0
    _ensure_tab(name, len(df.columns))
    svc = sheets_service().spreadsheets().values()
    head = _exec(svc.get(spreadsheetId=sheet_id(), range=f"'{name}'!1:1")).get("values", [])
    if not head:
        _exec(svc.update(spreadsheetId=sheet_id(), range=f"'{name}'!A1", valueInputOption="RAW",
                   body={"values": [list(df.columns)]}))
        cols = list(df.columns)
    else:
        cols = list(head[0])       # a copy, so the header change below is detected
        for c in df.columns:              # new columns go at the end of the header
            if c not in cols:
                cols.append(c)
        if cols != head[0]:
            _ensure_tab(name, len(cols))
            _exec(svc.update(spreadsheetId=sheet_id(), range=f"'{name}'!A1", valueInputOption="RAW",
                       body={"values": [cols]}))
    if head:
        _ensure_tab(name, len(cols))      # trims older tabs created 26 columns wide
    df = df.reindex(columns=cols)
    values = _clean(df)
    for i in range(0, len(values), CHUNK_ROWS):
        _exec(svc.append(spreadsheetId=sheet_id(), range=f"'{name}'!A1", valueInputOption="RAW",
                   insertDataOption="INSERT_ROWS", body={"values": values[i:i + CHUNK_ROWS]}))
    return len(df)


def _grid(name):
    meta = _exec(sheets_service().spreadsheets().get(
        spreadsheetId=sheet_id(), fields="sheets.properties(title,sheetId,gridProperties)"))
    for s in meta.get("sheets", []):
        if s["properties"]["title"] == name:
            return s["properties"]
    return None


def _set_rows(gid, nrows):
    _exec(sheets_service().spreadsheets().batchUpdate(spreadsheetId=sheet_id(), body={"requests": [{
        "updateSheetProperties": {"properties": {"sheetId": gid, "gridProperties": {"rowCount": max(2, nrows)}},
                                  "fields": "gridProperties.rowCount"}}]}))


def replace_tab(name, df):
    """Overwrite the tab with df. The new rows are written over the old ones first and only
    then is the grid shrunk to the new size (which removes the old leftover rows), so a
    failure part way never leaves the tab empty."""
    width = max(len(df.columns), 1)
    _ensure_tab(name)
    props = _grid(name)
    gp = props.get("gridProperties", {})
    old_cols = gp.get("columnCount", width)
    values = [list(df.columns)] + _clean(df)
    if gp.get("rowCount", 0) < len(values) or old_cols < width:
        _exec(sheets_service().spreadsheets().batchUpdate(spreadsheetId=sheet_id(), body={"requests": [{
            "updateSheetProperties": {"properties": {"sheetId": props["sheetId"], "gridProperties": {
                "rowCount": max(gp.get("rowCount", 0), len(values)), "columnCount": max(old_cols, width)}},
                "fields": "gridProperties.rowCount,gridProperties.columnCount"}}]}))
    svc = sheets_service().spreadsheets().values()
    for i in range(0, len(values), CHUNK_ROWS):
        _exec(svc.update(spreadsheetId=sheet_id(), range=f"'{name}'!A{i + 1}", valueInputOption="RAW",
                         body={"values": values[i:i + CHUNK_ROWS]}))
    fit(name, len(values), width)     # shrinking the grid removes the old rows/columns past the new data
    return len(df)


def fit(name, nrows=None, ncols=None):
    """Trim the tab's grid to its data (empty rows and columns count toward the Sheet's
    10 million cells). nrows/ncols default to the data size found in the tab."""
    props = _grid(name)
    if not props:
        return
    svc = sheets_service().spreadsheets().values()
    if ncols is None:
        head = _exec(svc.get(spreadsheetId=sheet_id(), range=f"'{name}'!1:1")).get("values", [[]])
        ncols = len(head[0]) if head and head[0] else 1
    if nrows is None:
        col = _exec(svc.get(spreadsheetId=sheet_id(), range=f"'{name}'!A:A")).get("values", [])
        nrows = len(col)
    gp = props.get("gridProperties", {})
    want_rows, want_cols = max(2, nrows), max(1, ncols)
    if gp.get("rowCount") == want_rows and gp.get("columnCount") == want_cols:
        return
    _exec(sheets_service().spreadsheets().batchUpdate(spreadsheetId=sheet_id(), body={"requests": [{
        "updateSheetProperties": {"properties": {"sheetId": props["sheetId"], "gridProperties": {
            "rowCount": want_rows, "columnCount": want_cols}},
            "fields": "gridProperties.rowCount,gridProperties.columnCount"}}]}))


APP_TABS = ("clarity_", "bing_daily", "bing_queries", "bing_pages", "bing_crawl", "bing_runs",
            "gsc_monthly_", "claude_suggestions", "README")


def fit_all():
    """One-off tidy-up (new tabs are created at the right size and appends add exact rows):
    fit() the tabs this app writes (column A always filled). Tabs people made themselves,
    the uploaded Copilot CSV and the hidden cache are left alone. Returns cells before/after."""
    meta = _exec(sheets_service().spreadsheets().get(
        spreadsheetId=sheet_id(), fields="sheets.properties(title,gridProperties)"))
    before = after = 0
    for s in meta.get("sheets", []):
        title = s["properties"]["title"]
        g = s["properties"].get("gridProperties", {})
        before += g.get("rowCount", 0) * g.get("columnCount", 0)
        if not title.startswith(APP_TABS):
            after += g.get("rowCount", 0) * g.get("columnCount", 0)
            continue
        fit(title)
        g2 = (_grid(title) or {}).get("gridProperties", {})
        after += g2.get("rowCount", 0) * g2.get("columnCount", 0)
    return before, after
