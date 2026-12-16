"""
Binaytara SEO Monitor — Authentication
Service-account credentials shared by GA4 and GSC clients.
Retry-wrapped to handle transient SSL/connection errors on
Streamlit Community Cloud.

Credentials come from the `[gcp_service_account]` secret (Streamlit Cloud), or,
when running on your own computer without that secret, from the JSON key file
named by the environment variable GOOGLE_APPLICATION_CREDENTIALS.
"""

import json
import os
import threading
import streamlit as st
from google.oauth2 import service_account
from google.analytics.data_v1beta import BetaAnalyticsDataClient
from googleapiclient.discovery import build
from utils import retry_on_ssl

SCOPES = [
    "https://www.googleapis.com/auth/analytics.readonly",
    "https://www.googleapis.com/auth/webmasters.readonly",
    "https://www.googleapis.com/auth/spreadsheets",
]


def get_secret(name, default=""):
    """A secret from Streamlit secrets (`name`), else the environment variable NAME.
    Also finds a key placed by mistake under a [section] header (e.g. below
    [gcp_service_account]), where TOML would otherwise hide it."""
    try:
        v = st.secrets.get(name)
        if not v:
            for sec in st.secrets.values():
                if hasattr(sec, "get") and not isinstance(sec, str) and sec.get(name):
                    v = sec.get(name)
                    break
        if v:
            return str(v).strip().strip('"').strip("'")
    except Exception:
        pass
    return os.environ.get(name.upper(), default).strip()


def _service_account_info():
    try:
        return dict(st.secrets["gcp_service_account"])
    except Exception:
        raw = os.environ.get("GCP_SERVICE_ACCOUNT_JSON", "").strip()   # GitHub Actions secret
        if raw:
            return json.loads(raw)
        key_file = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
        if key_file and os.path.exists(key_file):
            with open(key_file, encoding="utf-8") as f:
                return json.load(f)
        raise RuntimeError("No Google credentials: add [gcp_service_account] to the app's secrets, "
                           "or set GOOGLE_APPLICATION_CREDENTIALS to a service-account key file.")


@st.cache_resource(show_spinner=False)
def _credentials():
    """Build credentials once per app lifecycle."""
    return service_account.Credentials.from_service_account_info(_service_account_info(), scopes=SCOPES)


# One client per thread, never shared. Streamlit runs every browser session (and
# every rerun after a filter change) in its own thread, and the previous run can
# still be mid-request when the next one starts. The Search Console client's HTTP
# library (httplib2) is not thread-safe: two threads on one SSL connection corrupt
# it ("SSL record layer failure" errors, and at worst a "malloc(): ... corrupted"
# crash that kills the whole app). Separate clients per thread make that impossible.
_local = threading.local()


@retry_on_ssl(max_retries=3, delay=2.0)
def ga4_client() -> BetaAnalyticsDataClient:
    """GA4 Data API client for the current thread (retries on SSL failures).
    Uses the REST (HTTPS/JSON) transport, not gRPC, so no gRPC native code runs in
    the app; REST returns the same data (checked side by side on live reports)."""
    c = getattr(_local, "ga4", None)
    if c is None:
        c = _local.ga4 = BetaAnalyticsDataClient(credentials=_credentials(), transport="rest")
    return c


@retry_on_ssl(max_retries=3, delay=2.0)
def gsc_service():
    """Search Console service for the current thread (retries on SSL failures)."""
    s = getattr(_local, "gsc", None)
    if s is None:
        s = _local.gsc = build("searchconsole", "v1", credentials=_credentials(), cache_discovery=False)
    return s


@retry_on_ssl(max_retries=3, delay=2.0)
def sheets_service():
    """Google Sheets service for the current thread (stores Bing + Clarity history)."""
    s = getattr(_local, "sheets", None)
    if s is None:
        s = _local.sheets = build("sheets", "v4", credentials=_credentials(), cache_discovery=False)
    return s
