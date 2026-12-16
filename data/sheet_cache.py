"""
Binaytara SEO Monitor — keeps saved Google answers in the Google Sheet, so a reboot
does not start from empty.

data/store.py saves every GA4 / Search Console answer whose dates are final. On Streamlit
Cloud its folder is wiped by every reboot, so after a reboot the first visitors waited
while everything was fetched again. This module is a second copy of those answers in a
hidden tab (`_app_cache`) of the data Sheet:

  key | kind | saved_utc | part | parts | data

`data` is the answer as gzip + base64 text, split into 45,000-character parts (a cell
holds at most 50,000). One answer = `parts` consecutive rows. The tab is read in one
request when the app first needs an answer; each answer is then copied to disk when used.

New answers are written by a background thread in batches, so pages never wait for the
Sheet. If the tab grows past MAX_ROWS (about MAX_MB), it is emptied and fills up again with
what people look at. Any Sheet problem just means the answer is fetched from Google as
before: this module never breaks the app. It is switched on by app.py only, so the
collector (GitHub Actions) never writes here.
"""
import base64
import calendar
import gzip
import json
import queue
import re
import threading
import time

TAB = "_app_cache"
HEADER = ["key", "kind", "saved_utc", "part", "parts", "data"]
CHUNK = 45_000
MAX_MB = 20
MAX_ROWS = MAX_MB * 1_000_000 // CHUNK          # ~444 rows of up to 45,000 characters

_enabled = False
_index = None                  # "kind:hash" -> (first_row, parts)
_data = {}                     # "kind:hash" -> gzip+base64 text not yet used
_rows_used = 0
_lock = threading.Lock()
_queue = queue.Queue()
_flusher = None
_broken_until = 0.0
_pending = [0]                 # answers queued but not yet written


def enable():
    """Called by app.py: use the Sheet as a second store when a Sheet is configured."""
    global _enabled
    try:
        from data import sheets
        _enabled = sheets.configured()
    except Exception:
        _enabled = False


def active():
    return _enabled and time.time() >= _broken_until


def _fail():
    """Stop using the Sheet for 10 minutes after an error (quota, network...)."""
    global _broken_until
    _broken_until = time.time() + 600


def _svc():
    from auth import sheets_service
    return sheets_service().spreadsheets()


def _sid():
    from data import sheets
    return sheets.sheet_id()


def _ensure_tab():
    """Create the hidden tab with its header if missing."""
    s = _svc()
    meta = s.get(spreadsheetId=_sid(), fields="sheets.properties(title,sheetId)").execute()
    if any(x["properties"]["title"] == TAB for x in meta.get("sheets", [])):
        return
    s.batchUpdate(spreadsheetId=_sid(), body={"requests": [{"addSheet": {"properties": {
        "title": TAB, "hidden": True, "gridProperties": {"columnCount": len(HEADER), "rowCount": 2}}}}]}).execute()
    s.values().update(spreadsheetId=_sid(), range=f"'{TAB}'!A1", valueInputOption="RAW",
                      body={"values": [HEADER]}).execute()


def _epoch(s):
    try:
        return calendar.timegm(time.strptime(str(s), "%Y-%m-%d %H:%M:%S"))
    except Exception:
        return 0


def _load_index():
    """Read the whole tab in one request, once per app process (one request is much faster
    than one per answer). Answers older than STORE_MAX_AGE_DAYS are ignored (and saved again
    when re-fetched); if a key was saved more than once, the newest complete copy wins."""
    global _index, _rows_used
    from config import STORE_MAX_AGE_DAYS
    with _lock:
        if _index is not None:
            return _index
        idx, used = {}, 0
        try:
            res = _svc().values().get(spreadsheetId=_sid(), range=f"'{TAB}'!A2:F",
                                      valueRenderOption="UNFORMATTED_VALUE").execute()
            vals = res.get("values", [])
            used = len(vals)
            copies = {}                               # (key, saved) -> [first_row, parts, [chunks]]
            for i, r in enumerate(vals):
                k = r[0] if r else ""
                if not k:
                    continue
                saved = str(r[2]) if len(r) > 2 else ""
                c = copies.setdefault((k, saved), [i + 2, int(r[4]) if len(r) > 4 and str(r[4]).isdigit() else 1, []])
                c[2].append(str(r[5]) if len(r) > 5 else "")
            oldest_ok = time.time() - STORE_MAX_AGE_DAYS * 86400
            for (k, saved), (first, parts, chunks) in sorted(copies.items(), key=lambda x: x[0][1]):
                ep = _epoch(saved)
                if len(chunks) == parts and ep >= oldest_ok:
                    idx[k] = (first, parts)           # sorted by time: newest wins
                    _data[k] = ("".join(chunks), ep)
        except Exception as e:
            if "Unable to parse range" not in str(e):      # tab not created yet = empty
                _fail()
                return {}
        _index = idx
        _rows_used = used
        return _index


def get(key):
    """(rows, saved time as epoch seconds) for this key from the Sheet copy, or None."""
    if not active():
        return None
    try:
        _load_index()
        hit = _data.pop(key, None)                    # handed to the disk store, then freed
        if hit is None:
            return None
        data, ep = hit
        return json.loads(gzip.decompress(base64.b64decode(data)).decode("utf-8")), ep
    except Exception:
        return None


def put(key, kind, rows):
    """Queue this answer for the Sheet (written in the background)."""
    global _flusher
    if not active():
        return
    try:
        if key in _load_index():
            return
        data = base64.b64encode(gzip.compress(json.dumps(rows, default=str).encode("utf-8"), 6)).decode("ascii")
        chunks = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)] or [""]
        if len(chunks) > MAX_ROWS // 4:               # one huge answer would crowd out the rest
            return
        now = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
        with _lock:
            _pending[0] += 1
        _queue.put((key, [[key, kind, now, i + 1, len(chunks), c] for i, c in enumerate(chunks)]))
        with _lock:
            if _flusher is None or not _flusher.is_alive():
                _flusher = threading.Thread(target=_flush_loop, daemon=True)
                _flusher.start()
    except Exception:
        pass


def _flush_loop():
    """Write queued answers in batches; exits when the queue stays empty."""
    global _rows_used, _index
    while True:
        try:
            first = _queue.get(timeout=30)
        except queue.Empty:
            return
        batch = [first]
        time.sleep(3)                                 # collect what else the page load fetched
        while len(batch) < 40:
            try:
                batch.append(_queue.get_nowait())
            except queue.Empty:
                break
        n_batch = len(batch)
        try:
            _ensure_tab()
            idx = _load_index()
            batch = [(k, r) for k, r in batch if k not in idx]
            if not batch:
                continue
            rows = [row for _, r in batch for row in r]
            if _rows_used + len(rows) > MAX_ROWS:     # full: start again with what is used now
                _svc().values().clear(spreadsheetId=_sid(), range=f"'{TAB}'!A2:F").execute()
                with _lock:
                    _index, _rows_used = {}, 0
            res = _svc().values().append(spreadsheetId=_sid(), range=f"'{TAB}'!A1", valueInputOption="RAW",
                                         insertDataOption="INSERT_ROWS", body={"values": rows}).execute()
            m = re.search(r"![A-Z]+(\d+):", res.get("updates", {}).get("updatedRange", ""))
            if m:
                r = int(m.group(1))
                with _lock:
                    idx = _index if _index is not None else {}
                    for k, rr in batch:
                        idx[k] = (r, len(rr))
                        r += len(rr)
                    _index = idx
                    _rows_used += len(rows)
        except Exception:
            _fail()
        finally:
            with _lock:
                _pending[0] -= n_batch


def flush(timeout=60):
    """Wait until queued answers are written (used by tests)."""
    end = time.time() + timeout
    while time.time() < end and _pending[0] > 0:
        time.sleep(0.5)


def stats():
    """(answers in the Sheet, rows used) for the sidebar; (None, None) when off."""
    if not active():
        return None, None
    idx = _load_index()
    return len(idx), _rows_used
