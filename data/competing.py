"""
Binaytara SEO Monitor — competing pages (keyword cannibalization).

Looks at pairs of pages, not single searches: two of our pages showing for one search is
normal, so a pair only counts when the two pages share many searches and those searches are
a real part of BOTH pages' Google views.

  1. Same topic?  COMPETE_MIN_SHARED+ shared searches that make up COMPETE_MIN_OVERLAP+ of
                  each page's impressions (and COMPETE_MIN_IMPRESSIONS+ impressions each).
  2. Does it cost clicks?  For every shared search: the clicks the weaker page's impressions
                  would have earned at the stronger page's CTR, minus the clicks it got.
                  COMPETE_ACT_CLICKS+ = "Act", otherwise "Watch".
  3. A person reads both pages and decides; the data cannot tell whether readers need both.

Left out: branded searches (and misspellings of Binaytara), searches over COMPETE_MAX_WORDS
words (mostly AI-style prompts), pages about people, PDF copies and other subdomains. Pages
of ended conferences are removed when the list is shown (see drop_ended).

The search x page rows are large (~250,000), so only the finished pairs are saved, not the
rows. The period ends on a Sunday, so the result is worked out once a week.
"""
import re
from collections import defaultdict
from datetime import date, timedelta
from difflib import SequenceMatcher
from itertools import combinations
from urllib.parse import urlsplit

import pandas as pd
import streamlit as st

from config import (
    CACHE_TTL_MAIN, GSC_ROW_LIMIT, STORE_FINAL_AFTER_DAYS, COMPETE_WEEKS, COMPETE_MIN_SHARED,
    COMPETE_MIN_OVERLAP, COMPETE_MIN_IMPRESSIONS, COMPETE_MAX_WORDS, COMPETE_ACT_CLICKS,
)
from data.conferences import ENDED, page_label
from data.processing import classify_section, is_branded, normalize_path

HOSTS = {"binaytara.org", "www.binaytara.org"}
QUERY_MIN_IMPRESSIONS = 5     # a page counts for a search from this many impressions
CTR_MIN_IMPRESSIONS = 30      # the stronger page's CTR needs this many to be used
SHOWN_SEARCHES = 50           # shared searches kept per pair
VERSION = 1                   # raise when the calculation changes, so saved results are redone

_PEOPLE = re.compile(r"^/(projects/conferences/speakers|cancernews/contributors|about/team|journal/editorial-board)(/|$)")
_LISTING = re.compile(r"^(/projects/conferences(/(all|catalog)(/.*)?)?|/cancernews(/all-articles)?)$")
_EVENT = re.compile(r"^/projects/conferences/[^/]+")

COLUMNS = ["keep", "other", "shared", "overlap_keep", "overlap_other", "keep_clicks", "other_clicks",
           "keep_impressions", "other_impressions", "lost_clicks", "searches"]


def window(today=None):
    """(start, end): COMPETE_WEEKS full weeks ending on the last Sunday whose data is final."""
    last = (today or date.today()) - timedelta(days=STORE_FINAL_AFTER_DAYS)
    end = last - timedelta(days=(last.weekday() + 1) % 7)
    return str(end - timedelta(days=COMPETE_WEEKS * 7 - 1)), str(end)


def _misspelled_brand(query):
    return any(abs(len(w) - 9) <= 2 and SequenceMatcher(None, w, "binaytara").ratio() >= 0.8
               for w in query.lower().split())


def keep_search(query):
    return (len(query.split()) <= COMPETE_MAX_WORDS and not is_branded(query)
            and not _misspelled_brand(query))


def page_key(url):
    """Normalized path of a page that can compete, or None if it is left out."""
    if (urlsplit(url).hostname or "") not in HOSTS:
        return None
    p = normalize_path(url)
    return None if p.endswith(".pdf") or _PEOPLE.match(p) else p


def add_rows(pages, rows):
    """Add Search Console rows (keys = [query, page]) to pages: {path: {query: [clicks, impressions]}}."""
    keys, ok = {}, {}
    for r in rows:
        q, url = r["keys"]
        if url not in keys:
            keys[url] = page_key(url)
        p = keys[url]
        if p is None:
            continue
        if q not in ok:
            ok[q] = keep_search(q)
        if ok[q]:
            cell = pages[p].setdefault(q, [0, 0])
            cell[0] += r["clicks"]
            cell[1] += r["impressions"]


def find_pairs(pages):
    """Rows (in COLUMNS order) for every pair of pages that passes check 1."""
    total = {p: sum(v[1] for v in qs.values()) for p, qs in pages.items()}
    by_query = defaultdict(list)
    for p, qs in pages.items():
        for q, v in qs.items():
            if v[1] >= QUERY_MIN_IMPRESSIONS:
                by_query[q].append(p)
    shared = defaultdict(list)
    for q, ps in by_query.items():
        for pair in combinations(sorted(ps), 2):
            shared[pair].append(q)

    out = []
    for (a, b), qs in shared.items():
        if len(qs) < COMPETE_MIN_SHARED:
            continue
        clicks = {p: sum(pages[p][q][0] for q in qs) for p in (a, b)}
        views = {p: sum(pages[p][q][1] for q in qs) for p in (a, b)}
        if min(views.values()) < COMPETE_MIN_IMPRESSIONS or \
                min(views[p] / total[p] for p in (a, b)) < COMPETE_MIN_OVERLAP:
            continue
        if _LISTING.match(a) and _LISTING.match(b):     # the main (shortest) address, not a filtered view
            keep, other = sorted((a, b), key=lambda p: (len(p), p))
        else:
            keep, other = sorted((a, b), key=lambda p: (-clicks[p], -views[p], p))
        lost, searches = 0.0, []
        for q in qs:
            (kc, ki), (oc, oi) = pages[keep][q], pages[other][q]
            gone = max(0.0, oi * kc / ki - oc) if ki >= CTR_MIN_IMPRESSIONS else 0.0
            lost += gone
            searches.append([q, kc, oc, ki, oi, round(gone, 1)])
        searches.sort(key=lambda s: (-s[5], -min(s[3], s[4]), s[0]))
        out.append([keep, other, len(qs), views[keep] / total[keep], views[other] / total[other],
                    clicks[keep], clicks[other], views[keep], views[other], round(lost, 1),
                    searches[:SHOWN_SEARCHES]])
    out.sort(key=lambda r: (-r[9], -min(r[7], r[8]), r[0], r[1]))
    return out


@st.cache_data(ttl=CACHE_TTL_MAIN, max_entries=2, show_spinner=False)
def fetch_competing_pages(start, end):
    """All competing pairs for the period. Saved once worked out (disk + Google Sheet)."""
    from data import store
    from data.gsc import _query_api
    request = {"report": "competing_pages", "version": VERSION, "start": start, "end": end,
               "rules": [COMPETE_MIN_SHARED, COMPETE_MIN_OVERLAP, COMPETE_MIN_IMPRESSIONS, COMPETE_MAX_WORDS]}
    rows = store.get("competing", request)
    if rows is None:
        pages, first, last = defaultdict(dict), date.fromisoformat(start), date.fromisoformat(end)
        while first <= last:                  # 4 weeks at a time: Google lists more rows for shorter periods
            stop, row = min(first + timedelta(days=27), last), 0
            while True:
                part = _query_api({"startDate": str(first), "endDate": str(stop), "dimensions": ["query", "page"],
                                   "rowLimit": GSC_ROW_LIMIT, "startRow": row})
                add_rows(pages, part)
                if len(part) < GSC_ROW_LIMIT:
                    break
                row += GSC_ROW_LIMIT
            first = stop + timedelta(days=1)
        rows = find_pairs(pages)
        if pages:                             # never save an empty answer from Google
            store.put("competing", request, rows)
    return pd.DataFrame(rows, columns=COLUMNS)


def advice(keep, other, status):
    """What to do about one pair, in plain words."""
    if _LISTING.match(keep) and _LISTING.match(other):
        return ("Two listing pages showing much the same thing: check whether Google needs both. If not, "
                "redirect the weaker one or point its canonical tag to the page to keep")
    if _EVENT.match(keep) and _EVENT.match(other) and not (_LISTING.match(keep) or _LISTING.match(other)):
        return ("Two separate conferences: normal, do not merge. Make the city, date and topic clear in "
                "each title and heading")
    if _LISTING.match(keep) or _LISTING.match(other):
        return ("A listing page and a single page: usually keep both. Aim the listing at general searches "
                "and the other page at its own topic, and link them")
    if status == "Act":
        return ("Read both. Same question: move the useful parts into the page to keep, then redirect the "
                "other. Different readers: give each its own focus and title, and link them")
    return "Little or nothing lost now: check before writing another page on this topic"


def for_display(pairs, section_filter=None):
    """(pairs to show with status, advice and sections; number hidden because a conference has ended)."""
    if pairs.empty:
        return pairs.assign(status="", advice="", section_keep="", section_other=""), 0
    df = pairs.copy()
    df["section_keep"], df["section_other"] = df["keep"].map(classify_section), df["other"].map(classify_section)
    if section_filter and "All Sections" not in section_filter:
        df = df[df["section_keep"].isin(section_filter) | df["section_other"].isin(section_filter)]
    ended = (df["keep"].map(page_label) == ENDED) | (df["other"].map(page_label) == ENDED)
    df = df[~ended].copy()
    df["status"] = ["Act" if v >= COMPETE_ACT_CLICKS else "Watch" for v in df["lost_clicks"]]
    df["advice"] = [advice(k, o, s) for k, o, s in zip(df["keep"], df["other"], df["status"])]
    return df.reset_index(drop=True), int(ended.sum())


def table(df):
    """The pairs as a readable table, for the screen and for Excel."""
    return pd.DataFrame({
        "Status": df["status"], "Page to keep (suggested)": df["keep"], "Competing page": df["other"],
        "Est. clicks lost": df["lost_clicks"].astype(float).round(0), "Shared searches": df["shared"],
        "Overlap: page to keep": df["overlap_keep"].astype(float) * 100,
        "Overlap: competing page": df["overlap_other"].astype(float) * 100,
        "Clicks: page to keep": df["keep_clicks"], "Clicks: competing page": df["other_clicks"],
        "What to do": df["advice"]})
