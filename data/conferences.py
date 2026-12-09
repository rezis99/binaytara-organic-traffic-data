"""
Binaytara SEO Monitor — conference event dates.

Labels conference pages so pages of events that are already over are not treated as
optimization opportunities (their traffic is expected to fall after the event).

Source: data/conference_events.csv, built from the CMS export conferences_prod.csv
(slug, name, start/end date, type). type is "event" (dated conference), "course"
(OncoBlast on-demand course) or "webcast" (enduring recorded webcast); courses and
webcasts never end. Refresh the CSV from the CMS when new conferences are added;
until then, a conference slug with a past year in it is also treated as ended.
"""
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

import pandas as pd

from data.processing import normalize_path

CONF_PREFIX = "/projects/conferences/"
_FILE = Path(__file__).with_name("conference_events.csv")

ENDED = "Ended event"
UPCOMING = "Upcoming event"
SPEAKER = "Speaker page"


@lru_cache(maxsize=1)
def _events():
    """{slug: (type, end_date)} from the CMS export."""
    try:
        df = pd.read_csv(_FILE, dtype=str, encoding="utf-8")
    except FileNotFoundError:
        return {}
    out = {}
    for r in df.itertuples(index=False):
        try:
            end = date.fromisoformat(str(r.end_date)[:10])
        except ValueError:
            continue
        out[str(r.slug).strip().lower()] = (str(r.type), end)
    return out


def page_label(path, today=None):
    """'Ended event', 'Upcoming event', 'Speaker page' or '' for any page path or URL.
    Sub-pages of an event (sessions, disclosures) take the event's label."""
    p = normalize_path(path)
    if not p.startswith(CONF_PREFIX):
        return ""
    slug = p[len(CONF_PREFIX):].split("/")[0]
    if not slug:
        return ""
    if slug == "speakers":
        return SPEAKER
    today = today or date.today()
    ev = _events().get(slug)
    if ev:
        kind, end = ev
        if kind != "event":
            return ""
        return ENDED if end < today else UPCOMING
    # Not in the CMS export (older or newer than it): a past year in the slug means ended.
    m = re.match(r"^(20\d\d)-", slug) or re.search(r"-(20\d\d)$", slug)
    if m and int(m.group(1)) < today.year:
        return ENDED
    return ""


def add_event_label(df, path_col="page_path", col="Event"):
    """Return a copy of df with a column labelling conference pages."""
    out = df.copy()
    out[col] = out[path_col].apply(page_label) if not out.empty else pd.Series(dtype=str)
    return out


def is_ended(df, path_col="page_path"):
    """Boolean Series: True for pages of conferences that have already ended."""
    if df.empty:
        return pd.Series(dtype=bool)
    return df[path_col].apply(page_label) == ENDED
