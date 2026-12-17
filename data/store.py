"""
Binaytara SEO Monitor — on-disk store for Google API answers.

Every GA4 and Search Console request whose dates are all "final" (older than
config.STORE_FINAL_AFTER_DAYS) is saved to disk the first time it is fetched.
The next time anyone asks for the same thing, even after the app restarts, it
is read from disk instead of calling Google again. Recent days are never
stored, because Google still revises them.

A second copy goes to a hidden tab of the Google Sheet (data/sheet_cache.py), switched on
by app.py, so a Streamlit Cloud reboot (which empties the folder) does not start from empty.

Where the files go (first one that is set wins):
  1. environment variable BINAYTARA_DATA_DIR  (e.g. D:\\Binaytara Traffic Data)
  2. secret `data_dir` in .streamlit/secrets.toml
  3. a `.data_cache` folder next to app.py (on Streamlit Cloud this lasts
     until the app is rebooted or redeployed)

The store must never break the app: every read or write error is ignored and
the app simply calls Google as before.
"""
import gzip
import hashlib
import json
import os
import threading
import time
from datetime import date, timedelta

from config import STORE_FINAL_AFTER_DAYS, STORE_MAX_MB, STORE_MAX_AGE_DAYS

_lock = threading.Lock()
_writes = 0
_dir = None


def data_dir():
    """Folder that holds the stored answers (created on first use)."""
    global _dir
    if _dir is None:
        d = os.environ.get("BINAYTARA_DATA_DIR", "").strip()
        if not d:
            try:
                import streamlit as st
                d = str(st.secrets.get("data_dir", "")).strip()
            except Exception:
                d = ""
        if not d:
            d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".data_cache")
        _dir = d
    return _dir


def is_final(end):
    """True when every date up to `end` is old enough that Google will not change it."""
    try:
        return date.fromisoformat(str(end)[:10]) <= date.today() - timedelta(days=STORE_FINAL_AFTER_DAYS)
    except Exception:
        return False


def _hash(request):
    return hashlib.sha1(json.dumps(request, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _path(kind, request):
    h = _hash(request)
    return os.path.join(data_dir(), "api_cache", kind, h[:2], h + ".json.gz")


def get(kind, request):
    """Stored rows for this request, or None if not stored (or unreadable).
    Looks on disk first, then in the Google Sheet copy (data/sheet_cache.py)."""
    try:
        p = _path(kind, request)
        if os.path.exists(p) and time.time() - os.path.getmtime(p) < STORE_MAX_AGE_DAYS * 86400:
            with gzip.open(p, "rt", encoding="utf-8") as f:
                return json.load(f)["rows"]
    except Exception:
        pass
    try:
        from data import sheet_cache
        hit = sheet_cache.get(f"{kind}:{_hash(request)}")
        if hit is None:
            return None
        rows, saved_epoch = hit
        put(kind, request, rows, to_sheet=False)
        try:                                          # disk copy keeps the Sheet copy's age
            os.utime(_path(kind, request), (saved_epoch, saved_epoch))
        except OSError:
            pass
        return rows
    except Exception:
        return None


def put(kind, request, rows, to_sheet=True):
    """Save rows for this request (on disk, and in the Sheet copy when the app has
    switched it on). Silently does nothing on any error."""
    global _writes
    if to_sheet:
        try:
            from data import sheet_cache
            sheet_cache.put(f"{kind}:{_hash(request)}", kind, rows)
        except Exception:
            pass
    try:
        p = _path(kind, request)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = f"{p}.{os.getpid()}.{threading.get_ident()}.tmp"
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump({"kind": kind, "request": request, "saved": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "rows": rows}, f, default=str)
        os.replace(tmp, p)  # atomic: readers never see a half-written file
        with _lock:
            _writes += 1
            check = _writes % 50 == 1
        if check:
            _prune()
    except Exception:
        pass


def _prune():
    """Keep the store under STORE_MAX_MB by deleting the least recently saved files."""
    try:
        root = os.path.join(data_dir(), "api_cache")
        files = []
        for dp, _, names in os.walk(root):
            for n in names:
                fp = os.path.join(dp, n)
                try:
                    st_ = os.stat(fp)
                    files.append((st_.st_mtime, st_.st_size, fp))
                except OSError:
                    pass
        total = sum(s for _, s, _ in files)
        limit = STORE_MAX_MB * 1024 * 1024
        for _, size, fp in sorted(files):
            if total <= limit:
                break
            try:
                os.remove(fp)
                total -= size
            except OSError:
                pass
    except Exception:
        pass


def summary():
    """(number of stored answers, size in MB, folder) for the sidebar."""
    n, size = 0, 0
    root = os.path.join(data_dir(), "api_cache")
    try:
        for dp, _, names in os.walk(root):
            for name in names:
                if name.endswith(".json.gz"):
                    n += 1
                    try:
                        size += os.path.getsize(os.path.join(dp, name))
                    except OSError:
                        pass
    except Exception:
        pass
    return n, size / 1024 / 1024, data_dir()
