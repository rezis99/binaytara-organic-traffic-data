"""
Binaytara SEO Monitor — Google Sheet storage for Bing + Clarity history.

Clarity's API only returns the last 1-3 days and Bing keeps about 8 months, so
the collector (collector.py) saves both into one Google Sheet that the service
account can edit. Each kind of data has its own tab; the first row is the header.

The Sheet ID comes from the secret `data_sheet_id` (env DATA_SHEET_ID). It is
kept out of the repo because the repo is public.
"""
import pandas as pd
from auth import sheets_service, get_secret
from utils import retry_on_ssl


def sheet_id():
    return get_secret("data_sheet_id")


def configured():
    return bool(sheet_id())


@retry_on_ssl(max_retries=3, delay=2.0)
def _tabs():
    meta = sheets_service().spreadsheets().get(spreadsheetId=sheet_id(), fields="sheets.properties").execute()
    return {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}


def _ensure_tab(name):
    if name not in _tabs():
        sheets_service().spreadsheets().batchUpdate(
            spreadsheetId=sheet_id(),
            body={"requests": [{"addSheet": {"properties": {"title": name}}}]}).execute()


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
def append_rows(name, df):
    """Append df to the tab, creating it (with df's header) if needed."""
    if df is None or df.empty:
        return 0
    _ensure_tab(name)
    svc = sheets_service().spreadsheets().values()
    head = svc.get(spreadsheetId=sheet_id(), range=f"'{name}'!1:1").execute().get("values", [])
    if not head:
        svc.update(spreadsheetId=sheet_id(), range=f"'{name}'!A1", valueInputOption="RAW",
                   body={"values": [list(df.columns)]}).execute()
        cols = list(df.columns)
    else:
        cols = head[0]
        for c in df.columns:              # new columns go at the end of the header
            if c not in cols:
                cols.append(c)
        if cols != head[0]:
            svc.update(spreadsheetId=sheet_id(), range=f"'{name}'!A1", valueInputOption="RAW",
                       body={"values": [cols]}).execute()
    df = df.reindex(columns=cols)
    svc.append(spreadsheetId=sheet_id(), range=f"'{name}'!A1", valueInputOption="RAW",
               insertDataOption="INSERT_ROWS", body={"values": _clean(df)}).execute()
    return len(df)


@retry_on_ssl(max_retries=3, delay=2.0)
def replace_tab(name, df):
    """Overwrite the tab with df (used for Bing history after merging old + new rows)."""
    _ensure_tab(name)
    svc = sheets_service().spreadsheets().values()
    svc.clear(spreadsheetId=sheet_id(), range=f"'{name}'").execute()
    svc.update(spreadsheetId=sheet_id(), range=f"'{name}'!A1", valueInputOption="RAW",
               body={"values": [list(df.columns)] + _clean(df)}).execute()
    return len(df)
