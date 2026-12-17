# Binaytara SEO Monitor (v3)

Interactive GA4 + Google Search Console organic-traffic monitor for binaytara.org.
Real data only: GSC clicks/impressions/CTR/position and GA4 organic users.

## v3: lightweight architecture for Streamlit free plan

### What changed from v2
v2 crashed after 2-3 filter changes because two data fetchers pulled 1M+ and 4.5M+ rows,
exceeding the free plan's 1 GB RAM. v3 fixes this with a tiered loading architecture:

**Tier 1 (always loaded, tiny):** Daily site totals from GA4 + GSC (~360 rows total).
Powers the hero chart, exact trend, and scorecards.

**Tier 2 (per-tab, moderate):** Page summaries (~6K rows each), section daily data
(5 small API calls per source, ~180 rows each instead of 1M+), country and device data.
Loaded when the tab opens, cached with max_entries=5.

**Tier 3 (on demand, one click):** Per-page daily trend, per-page query drill-down,
position-bucket trend (limited to 60 days max). Loaded only when you explicitly ask.

**Result:** Initial load drops from ~35 API calls / ~1.4 GB to ~8 calls / ~19 MB.
Filter changes stay within 39 MB worst case. No more crashes.

### New features
- **Decline drill-down:** When traffic drops, select a declining page and see which
  specific queries lost clicks, with position changes. One API call per page, on demand.
- **Per-page daily trend:** Select any page on the Pages tab to load its day-by-day
  traffic from GA4 and GSC, with inline query view.
- **Section over time with GSC clicks:** Both GA4 users (solid lines) and GSC clicks
  (dotted lines) per section, each fetched via an API-level page filter (~180 rows per
  section instead of 1,080,000).
- **Traffic overlay:** Check both "Organic Traffic" and "Total Traffic" to see both
  lines on the same chart.
- **Month-to-date pace card:** Lazy-loaded (collapsed by default, loads on expand).
  Shows this month vs same days last month, projected month-end, and last month actual.
- **SSL retry:** All API calls retry up to 3 times on transient SSL errors.

### Reference
`docs/TECHNICAL_REFERENCE.md` explains every number, how it is calculated and how to verify
it. Give it to anyone (or any AI) reading the dashboard or its Excel export.

### Conference dates
`data/conference_events.csv` (slug, name, start/end date, type) lets the app recognise
conferences that have already ended, so they are never listed as optimization opportunities.
Rebuild it from the CMS export (`conferences_prod.csv`) when new conferences are published.
It holds event data only: never add people's names, emails or social links (this repo is public).

### Crash fix and saved data (v3.3)
- The app crashed (`malloc(): ... corrupted`) when filters changed because every viewer and rerun
  shared one Search Console connection, which is not thread-safe. Each thread now gets its own
  client (`auth.py`), and GA4 uses REST instead of gRPC.
- Answers for dates 5+ days old are saved to disk and reused (`data/store.py`), so the app calls
  Google less and loads faster. Folder: env `BINAYTARA_DATA_DIR`, secret `data_dir`, or `.data_cache/`.
  Never committed (see `.gitignore`).

### Bing and Microsoft Clarity (v3.4)
Two tabs: **🅱 Bing** (Bing vs Google by page template, Bing searches, crawl/index health) and
**🖱 UX (Clarity)** (scroll, active time and frustration signals by page template and device, with a
"fix first" page list). History is kept in a Google Sheet shared with the service account, because
Clarity's API only returns the last 3 days. `collector.py` fills it every day (GitHub Actions
`.github/workflows/collect.yml`, plus a background safety net in the app). Secrets:
`bing_api_key`, `clarity_api_token`, `data_sheet_id` (Streamlit) or the same names in capitals plus
`GCP_SERVICE_ACCOUNT_JSON` (GitHub Actions). See docs/TECHNICAL_REFERENCE.md.

### AI advice (v3.5, v3.6)
The **🧠 AI advice** tab sends a digest of the dashboard's numbers (for the sidebar's dates,
channels and sections) to an AI and shows prioritized, evidence-backed actions, with follow-up
questions. It uses **Google Gemini** (free tier, secret `gemini_api_key` from aistudio.google.com)
or **Claude** (paid per use, secret `anthropic_api_key`); if both are set, Claude is used.
Answers are saved to the Sheet tab `claude_suggestions`. The Bing tab also accepts Bing's AI
Performance (Copilot citations) CSV.

### Search Console archive (v3.6)
Search Console deletes data after 16 months. Each complete month is copied into the Sheet
(`gsc_monthly_site`, `gsc_monthly_pages`, `gsc_monthly_queries`, `gsc_monthly_countries`, plus a
`README` tab explaining every column) so it can be analysed later outside the dashboard. The
first run filled every month Google still had (Aug 2025 onward).

### Faster loading and a tidier Sheet (v3.7)
- Only the open tab is computed (it used to be all nine on every page load). Default period: Last 7 days.
- Saved Google answers are also kept in a hidden Sheet tab (`_app_cache`), so a Streamlit
  reboot no longer starts from empty.
- Bing history is appended (new final rows only) instead of erased and rewritten daily;
  rewrites, when needed, write the new rows before removing old ones. Tabs are trimmed to
  their data (empty cells count toward the Sheet's 10 million).

### Run on your own computer
Set `GOOGLE_APPLICATION_CREDENTIALS` to the service-account key file and, optionally,
`BINAYTARA_DATA_DIR` to the folder for saved data, then run `run_local.bat` (instructions inside).

### Deploy
1. Service account with GA4 Viewer (468739074) and GSC Full (sc-domain:binaytara.org).
2. Push to GitHub, deploy on Streamlit Community Cloud, main file: `app.py`.
3. Advanced settings → Secrets → paste service-account JSON as `[gcp_service_account]`.
