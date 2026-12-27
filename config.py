"""
Binaytara SEO Monitor v3 — Configuration
"""

GA4_PROPERTY_ID = "468739074"
GSC_SITE_URL = "sc-domain:binaytara.org"
SITE_DOMAIN = "https://binaytara.org"

# Section definitions (order matters; first match wins)
SECTIONS = [
    {"name": "TCN",         "prefix": "/cancernews",           "gsc_pattern": "binaytara.org/cancernews"},
    {"name": "Journal",     "prefix": "/journal",              "gsc_pattern": "binaytara.org/journal"},
    {"name": "Conferences", "prefix": "/projects/conferences", "gsc_pattern": "binaytara.org/projects/conferences"},
    {"name": "OncoBlast",   "prefix": "/projects/oncoblast",   "gsc_pattern": "binaytara.org/projects/oncoblast"},
]
DEFAULT_SECTION = "Main Site"

# Page templates (finer than sections; first match wins). Used to judge pages that
# share a layout together, e.g. every TCN article, instead of page by page.
# (name, section, regex on the normalized path)
TEMPLATES = [
    ("Home",                 "Main Site",   r"^/$"),
    ("TCN article",          "TCN",         r"^/cancernews/article/"),
    ("TCN contributor",      "TCN",         r"^/cancernews/contributors/"),
    ("TCN hub & lists",      "TCN",         r"^/cancernews(/|$)"),
    ("Journal article",      "Journal",     r"^/journal/article/"),
    ("Journal hub & lists",  "Journal",     r"^/journal(/|$)"),
    ("Conference speaker",   "Conferences", r"^/projects/conferences/speakers(/|$)"),
    ("Conference hub",       "Conferences", r"^/projects/conferences$"),
    ("Conference page",      "Conferences", r"^/projects/conferences/"),
    ("OncoBlast course",     "OncoBlast",   r"^/projects/oncoblast/courses/"),
    ("OncoBlast hub & other","OncoBlast",   r"^/projects/oncoblast(/|$)"),
    ("Conference app (reg/CFP)", "Main Site", r"^/conference(/|$)"),
    ("News post",            "Main Site",   r"^/news/[^/]+/"),
    ("About & team",         "Main Site",   r"^/about(/|$)"),
    ("Awards & grants",      "Main Site",   r"award|grant"),
    ("Donate & support",     "Main Site",   r"donat|support|fundrais|volunteer"),
    ("Careers",              "Main Site",   r"^/careers(/|$)"),
]
OTHER_TEMPLATE = "Other main-site page"

SECTION_COLORS = {
    "TCN": "#1B3A6B", "Journal": "#2E8B57", "Conferences": "#C77C2E",
    "OncoBlast": "#7E4E9B", "Main Site": "#5F6B7A",
}

BRANDED_TERMS = ["binaytara", "binay tara", "the cancer news", "oncoblast", "ijccd", "binaytara foundation"]

CHANNEL_OPTIONS = [
    "Organic Search", "Direct", "Referral", "Organic Social",
    "Paid Search", "Paid Other", "Cross-network", "Email",
    "AI Assistant", "Organic Video", "Organic Shopping", "Paid Social",
]

# Google Search Console logging issue: impressions (and so CTR and average position)
# are unreliable between these dates; clicks are fine. Comparisons that touch this
# window get a warning. Source: conference-pages audit data guide (2026-12-02).
GSC_LOGGING_ISSUE = ("2025-05-13", "2026-04-27")

# Google AI answers (AI Overviews + AI Mode, combined) in Search Console.
# Fetched with the Search Analytics API's scope="generativeAi". Google has no data
# before this date. It cannot be grouped or filtered by query and has no position.
AI_DATA_START = "2026-05-18"
AI_COLOR = "#D97B1F"        # AI answers (orange)
REGULAR_COLOR = "#2F6DB5"   # regular (non-AI) Google results (blue)
# Pair checked with the dataviz palette validator: colour-blind safe on white.
AI_DEPENDENT_SHARE = 0.5          # page gets >= 50% of its Google clicks from AI answers
AI_DEPENDENT_MIN_CLICKS = 50      # ...and at least this many Google clicks
AI_LOW_CTR = 0.005                # "cited but rarely clicked": AI CTR below 0.5%
AI_LOW_CTR_MIN_IMPRESSIONS = 1000 # ...with at least this many AI impressions
AI_NOT_CITED_MAX_POSITION = 10    # "ranks but not cited": average position 10 or better
AI_NOT_CITED_MIN_IMPRESSIONS = 1000
AI_MOVE_MIN_CLICKS = 20           # page movement chart: pages with 20+ clicks in either period
CORR_MIN_WEEKS = 8                # fewer full weeks than this: too little data for a correlation

DATA_LAG_DAYS = 3
DEFAULT_PRESET = "Last 7 days"
DATE_PRESETS = {"Last 7 days": 7, "Last 28 days": 28, "Last 3 months": 90,
                "Last 6 months": 180, "Last 12 months": 365, "Custom": None}
ROLLING_WINDOW_DAYS = 28
GRANULARITY_OPTIONS = ["Daily", "Weekly", "Monthly"]
SMOOTHING_OPTIONS = ["Raw", "7-day average", "28-day average"]

# Cache: TTL + max_entries caps memory on the free plan (1 GB)
CACHE_TTL_MAIN = 3600
CACHE_TTL_QUERY = 1800
CACHE_MAX_ENTRIES = 5  # per function; prevents filter-change memory buildup

# On-disk store (data/store.py): answers for dates at least this many days old are
# saved and reused, even after a restart. Folder: env BINAYTARA_DATA_DIR, secret
# data_dir, or .data_cache next to app.py. Oldest files are deleted above STORE_MAX_MB.
STORE_FINAL_AFTER_DAYS = 5
STORE_MAX_MB = 500
STORE_MAX_AGE_DAYS = 7      # saved answers are re-fetched after this, so any later correction
                            # Google makes to old data shows up within a week

# ── Bing Webmaster Tools + Microsoft Clarity (stored in a Google Sheet) ──
# Secrets (Streamlit "Secrets" box, or environment variables of the same name in
# capitals when running locally / in GitHub Actions):
#   bing_api_key, clarity_api_token, data_sheet_id
# The Sheet ID stays in secrets, never in this public repo.
BING_SITE_URL = "https://binaytara.org/"
# Collect every day: one day of page x device data is already ~800 rows and the API cuts
# every answer at 1,000 rows, so 2-3 day windows would silently lose pages. Sample size is
# not affected: the UX tab combines all daily collections in the chosen date range.
CLARITY_COLLECT_EVERY_DAYS = 1
CLARITY_MAX_DAYS = 3             # the API only returns the last 1-3 days
# One API call each per collection (Clarity allows 10 calls per project per day).
CLARITY_QUERIES = {
    "url":            ["URL"],
    "url_device":     ["URL", "Device"],
    "channel_device": ["Channel", "Device"],
    "source_device":  ["Source", "Device"],
}
CLARITY_MIN_SESSIONS = 200       # fewer sessions than this: "not enough data", never flagged
CLARITY_PAGE_MIN_SESSIONS = 30   # per-page rows need at least this many sessions to be judged
AI_SOURCES = ["chatgpt", "openai", "perplexity", "copilot", "gemini", "claude", "deepseek", "you.com", "meta.ai"]

GA4_ROW_LIMIT = 100_000
GSC_ROW_LIMIT = 25_000
GSC_QUERY_ROW_LIMIT = 25_000

# Striking distance
STRIKING_BAND_PRESETS = {
    "11–20 (page 2, standard)": (11, 20), "8–20 (bottom of page 1 + page 2)": (8, 20),
    "5–20 (wide)": (5, 20), "4–15 (AI-era)": (4, 15),
}
STRIKING_MIN_IMPRESSIONS = 50
CTR_OPP_MIN_IMPRESSIONS = 100
CTR_OPP_MAX_CTR = 0.02
POSITION_BUCKETS = [("1–3 (Top 3)", 1, 3), ("4–10 (Page 1)", 4, 10),
                    ("11–20 (Page 2)", 11, 20), ("21–50", 21, 50), ("51+", 51, 1000)]

# Competing pages (data/competing.py): two pages that show for the same searches
COMPETE_WEEKS = 13              # always the last 13 full weeks, whatever the sidebar says
COMPETE_MIN_SHARED = 5          # at least this many shared searches
COMPETE_MIN_OVERLAP = 0.20      # ...that are at least this share of EACH page's impressions
COMPETE_MIN_IMPRESSIONS = 300   # ...with at least this many impressions on each page
COMPETE_MAX_WORDS = 10          # longer searches are mostly AI-style prompts
COMPETE_ACT_CLICKS = 30         # "Act" from this many estimated lost clicks, otherwise "Watch"

DECLINE_MIN_CHANGE_PCT = -0.15
DECLINE_MIN_PREV_USERS = 20
GROWTH_MIN_CHANGE_PCT = 0.25
GROWTH_MIN_CURR_USERS = 30

BRAND_NAVY = "#1B3A6B"; BRAND_GREEN = "#1E7E34"; BRAND_RED = "#DC3545"; BRAND_GRAY = "#5F6B7A"; BRAND_LIGHT_BLUE = "#E8F0FE"
