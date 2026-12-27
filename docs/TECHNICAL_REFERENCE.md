# Binaytara SEO Monitor — Technical Reference & Data Dictionary

Last updated: Dec 9, 2026 (matches the code in this repository; update it with every change).

## Purpose & Audience

This document is the single source of truth for how the Binaytara SEO Monitor collects, calculates, and displays every number. Pass it to any LLM, analyst, or team member before they interpret the tool's data, so they know exactly what each metric means, how it was computed, what its limitations are, and how to verify it against GA4 or Google Search Console directly.

**Who should read this:**

- Any LLM (Claude, ChatGPT, Gemini, etc.) receiving the tool's exported Excel file for analysis. Feed this document alongside the Excel so the LLM knows the precise meaning of each column, which numbers are deduplicated and which are not, and which comparisons are valid.
- SEO team members reviewing the dashboard for the first time.
- Anyone presenting the data to stakeholders who may ask "where does this number come from?"

## Architecture Overview

The tool is a Python Streamlit app deployed on Streamlit Community Cloud (free plan: 1 GB RAM). It connects to two Google APIs using a service account:

1. **Google Analytics 4 (GA4) Data API v1beta** — property ID `468739074` (the "BTF main / New BTF We..." property). Provides user counts, sessions, page views, engagement, and country data for binaytara.org.
2. **Google Search Console (GSC) Search Analytics API** — site `sc-domain:binaytara.org`. Provides clicks, impressions, click-through rate (CTR), and average position for Google Search specifically.

The app makes live API calls on each page load, cached in memory for 1 hour (page/daily data) or 30 minutes (query-level data), with a cap of 5 entries per function to stay within the 1 GB RAM limit. There is no database and no background jobs. The only data file in the repo is `data/conference_events.csv` (conference names, URL slugs and dates; no personal data), used to recognise conferences that have already ended.

**On-disk store (`data/store.py`).** Every GA4 or Search Console request whose end date is at least 5 days old (`STORE_FINAL_AFTER_DAYS`) is saved to disk as gzipped JSON the first time it is fetched, and read back from disk after that, even after a restart. Recent days are always fetched live, because Google still revises them, so numbers never go stale. The folder is the environment variable `BINAYTARA_DATA_DIR`, else the secret `data_dir`, else `.data_cache/` next to `app.py` (on Streamlit Cloud this lasts until the app is rebooted). The oldest files are deleted when the store passes 500 MB (`STORE_MAX_MB`). Any store error is ignored and the app calls Google instead. The folder is in `.gitignore`: traffic data is never committed to this public repo.

**Key architectural decisions:**

- Section-over-time data (TCN, Journal, etc.) uses one small API call per section (\~180 rows each) via API-level page-path filters, instead of pulling all 6,000+ pages × all days (which would exceed 1 GB RAM).
- Heavy calls (daily query-level data for position-bucket trends) are behind a manual "Load" button and limited to 60-day ranges.
- The month-to-date card and the all-time history chart use dimensionless or yearMonth queries for GA4 user counts, so GA4 itself computes the deduplicated total (never summed from daily values).
- SSL/connection errors are retried up to 3 times automatically.
- **One Google API client per thread, never shared (`auth.py`).** Streamlit runs each viewer, and each rerun after a filter change, in its own thread, and a previous run can still be mid-request. The Search Console client's HTTP library (httplib2) is not thread-safe: in testing, 8 threads sharing one client killed the Python process with heap corruption every time, the same `malloc(): ... corrupted` crash seen on Streamlit Cloud; with one client per thread, 48 of 48 requests succeeded. GA4 uses the REST transport instead of gRPC, which returns the same data.
- Python version is pinned to 3.11 via `.python-version` for stability.

## Data Sources: GA4 vs GSC

These are two completely separate systems with different coverage, different metrics, and different counting methods. Confusing them is the most common source of misinterpretation.

| Aspect | GA4 (Google Analytics 4) | GSC (Google Search Console) |
| --- | --- | --- |
| What it measures | User behavior on the website after they arrive | Search performance in Google's search results before the click |
| Coverage | All traffic sources: Google, Bing, Yahoo, DuckDuckGo, Direct, Social, Referral, Email, etc. | Google Search only (no Bing, no Yahoo, no DuckDuckGo) |
| Key metrics | Total users, sessions, new users, page views, engagement rate, session duration | Clicks, impressions, CTR, average position |
| "Organic" means | sessionDefaultChannelGroup = "Organic Search" (all search engines combined) | Google Search only (there is no "Bing" data in GSC) |
| User counting | Deduplicated per query range: a user visiting 5 times in 30 days = 1 user for that 30-day query. But if you query day-by-day and sum, the same user counts once per day they visited = inflated total. | Clicks are plain counts (not unique-person). Impressions are per-query-per-day appearances. Neither is deduplicated across days. Summing is accurate. |
| Data freshness | 24 to 48 hours lag (the tool excludes the most recent 3 days to avoid partial data) | 48 to 72 hours lag (same 3-day exclusion) |
| Data retention | Unlimited (goes back to when the GA4 property was created) | \~16 months rolling (older data is permanently deleted by Google) |
| Position meaning | Not available in GA4 | Impression-weighted average position across all impressions for that query/page in the date range. NOT a daily rank, NOT a live SERP position. |
| Query data | Not available in GA4 (GA4 does not know what search queries brought traffic) | Available: the actual search queries users typed. But Google anonymizes very low-volume queries, so query-level clicks never sum to the site total. |

**Critical rule for any LLM reading this data:** when you see a "users" number, never sum it across days, pages, or sections to derive a total. Each such sum overcounts. The only accurate total-users number is one queried directly from GA4 for that exact date range in a single API call. The tool's scorecards and MTD card do this correctly. The section and page tables inherently sum across pages (each page's user count is independently deduplicated, but a user visiting 3 pages counts in all 3).

Clicks, impressions, and sessions CAN be summed across days, pages, and sections without inflation, because they are event counts, not unique-person metrics.

## Metrics Dictionary

Every metric shown in the tool, what it means, how it is calculated, and how to verify it.

| Metric | Source | What it means | How it is calculated in the tool | How to verify in GA4/GSC | Can you sum it across days? | Can you sum it across pages? |
| --- | --- | --- | --- | --- | --- | --- |
| Users (scorecard) | GA4 | The number of distinct people who visited through the channels picked in the sidebar (default Organic Search = any search engine), in the selected sections and date range | One dimensionless API call filtered to those channels (and sections): GA4 deduplicates across the full range internally. Matches GA4 Explore exactly. | GA4 Explore → no Row dimension → Values: Total users → Filter: Session default channel group = the picked channel(s) → same dates | No. Summing daily users double-counts repeat visitors. | No. Summing per-page users double-counts multi-page visitors. |
| Organic users (per page) | GA4 | The number of distinct people who visited that specific page via any search engine | One API call with pagePath dimension; GA4 deduplicates within each page row for the date range | GA4 Explore → Rows: Page path → filter to that path + Organic Search → same dates | No | Not applicable (already one page) |
| Organic users (per section) | GA4 | Sum of per-page users for all pages in that section | Summed from the page-level table (not a single dedup query) | GA4 Explore → Rows: Page path → filter pagePath begins with /cancernews + Organic Search → sum the users column | No | Already summed. The result is HIGHER than a true section-wide dedup. |
| GSC clicks | GSC | Number of times a user clicked through from Google Search to binaytara.org | Summed from daily or page-level GSC data. Clicks are plain counts, not unique-person. | Search Console → Performance → Search results → same dates → Clicks | Yes (clicks are additive) | Yes (clicks are additive) |
| GSC impressions | GSC | Number of times a binaytara.org page appeared in Google Search results | Summed from GSC data. An impression = one appearance for one query on one day. | Search Console → Performance → same dates → Impressions | Yes | Yes |
| CTR | GSC | Click-through rate: what fraction of impressions resulted in a click | clicks ÷ impressions for the same scope (site, page, or query) | Search Console → Performance → same dates → CTR | No (must be recomputed as total clicks ÷ total impressions) | No (same reason) |
| Average position | GSC | The average ranking position in Google Search, weighted by impressions | Computed as (sum of position × impressions) ÷ (sum of impressions) across all queries/pages in scope. This is an impression-weighted average, NOT a daily rank check. | Search Console → Performance → same dates → Average position | No (must be recomputed as weighted average) | No (same) |
| Sessions | GA4 | Number of individual browsing sessions (a returning user generates multiple sessions) | Summed from GA4 data. Sessions are event counts, not unique-person. | GA4 Reports → Acquisition → same dates → Sessions | Yes | Yes |
| Month-to-date users | GA4 | True deduplicated users (channels picked in the sidebar) from the 1st of the current month through today minus 3 days | One dimensionless API call for the exact MTD range | GA4 Explore → same date range (1st of month to today minus 3) → Total users → channel filter (default Organic Search) | Not applicable (single range query) | Not applicable |
| Projected month-end | Calculated | An estimate of where the month will finish based on the pace so far | (MTD users ÷ days elapsed) × days in month. This is a linear projection, not a GA4 number. | Cannot be verified in GA4 (it is a forecast, not a measurement) | Not applicable | Not applicable |
| Monthly users (all-time chart) | GA4 | True deduplicated users (channels picked in the sidebar) for each calendar month | One API call with yearMonth dimension; each row is GA4's own monthly dedup | GA4 Explore → Rows: Year month of session → Values: Total users → channel filter (default Organic Search) | Not applicable (each bar is already one month) | Not applicable |
| Rolling 28-day total (hero chart) | GA4 + GSC | The sum of the previous 28 daily values, plotted at monthly scale | For GSC clicks: accurate (clicks are additive). For GA4 users: runs higher than a true 28-day dedup because daily unique users are summed. | GSC: compare to Search Console "last 28 days" ending on that date. GA4: treat as a trend line, not an exact count. | This IS a 28-day sum (by design) | Not applicable |

## Section Definitions

Every page on binaytara.org is classified into exactly one section based on its URL path. The first matching rule wins:

| Section | URL rule | What it covers | Example pages |
| --- | --- | --- | --- |
| TCN | Path begins with `/cancernews` | The Cancer News: cancer education articles, news coverage, expert interviews | /cancernews/article/does-stage-4-cancer-always-mean-the-end |
| Journal | Path begins with `/journal` | IJCCD: the International Journal of Cancer Care and Delivery, plus conference abstracts | /journal/articles/conference-abstracts |
| Conferences | Path begins with `/projects/conferences` | 60+ annual hematology/oncology conferences, enduring courses, CME programs | /projects/conferences/schd27 |
| OncoBlast | Path begins with `/projects/oncoblast` | The free CME app: courses, modules, learning resources | /projects/oncoblast/courses |
| Main Site | Everything else (no prefix match) | Homepage, About, Research Grants, Careers, Donate, Nepal programs, all other pages | /, /about, /research-grants, /careers |

**How sections work in the tool:**

- GA4 section-daily data: one API call per section, filtering `pagePath begins with [prefix]`. This returns \~180 rows per section (one per day), not the full 6,000-page dataset.
- GSC section-daily data: one API call per section, filtering `page contains [gsc_pattern]` (e.g., `binaytara.org/cancernews`). Same lightweight approach.
- Main Site daily data: computed as the site-wide total minus the sum of all named sections.
- Section assignment in the page table: Python function `classify_section(path)` applies the same prefix rules after normalizing the URL (lowercasing, stripping trailing slashes, removing query parameters).

**For LLMs:** when you see a "section" column in the exported data, these are the only five values. If you need to filter or group, use these exact strings.

## Date Handling

**Data lag (3 days):** Both GA4 and GSC need 2 to 3 days to finalize their data. The tool subtracts 3 days from today to determine the latest safe date. If today is December 9, the latest data shown is December 6. This prevents charts from showing an artificial dip at the end of the range due to incomplete processing.

**Preset date ranges:**

| Preset | Current period | Comparison period |
| --- | --- | --- |
| Last 7 days | (today minus 3) back 7 days | The 7 days immediately before the current period |
| Last 28 days | (today minus 3) back 28 days | The 28 days immediately before |
| Last 3 months | (today minus 3) back 90 days | The 90 days immediately before |
| Last 6 months | (today minus 3) back 180 days | The 180 days immediately before |
| Last 12 months | (today minus 3) back 365 days | The 365 days immediately before |
| Custom | User picks start and end dates | User picks comparison start and end dates independently |
| Any preset + "Same period last year" | as above | The same dates 52 weeks earlier (weekdays line up; useful for seasonal pages such as conferences) |
| Specific dates | A single day (Date B) | A single day (Date A) |

**Comparison logic:** When "Compare with previous period" is checked, every metric shows both the current value and the previous value with the absolute change and percentage change. The two periods can be different lengths (the tool allows this, since sometimes you want to compare a 30-day campaign against a different-length baseline). When unchecked, only current-period data is shown.

**Specific dates mode:** Compares exactly one day against another (e.g., October 30 vs November 13). Each "period" is a single day. Useful for before/after checks around a specific change or Google update.

**Month-to-date (MTD) card:** Always uses the current calendar month. "This month so far" = 1st of the month through (today minus 3 days). "Last month same period" = 1st of the previous month through the same day-of-month in the previous month. "Projected month-end" = (total so far ÷ days elapsed) × days in the month. This is a linear estimate, not a GA4 measurement.

**GSC 16-month retention limit:** Google Search Console permanently deletes data older than approximately 16 months. The all-time history chart requests GSC data going back \~16 months (480 days). GA4 data goes back to when the property was created (no retention limit).

**Resampling (granularity toggle):**

- Daily: raw daily values, no aggregation.
- Weekly: pandas `W-MON` bins (weeks ending on Monday). The last partial week is kept if it contains any real data. Clicks and impressions are summed. CTR and position are recomputed as impression-weighted averages (never plain-averaged, which would be mathematically wrong).
- Monthly: pandas `MS` bins (month-start). Same rules as weekly.
- Bins with zero data are dropped automatically.

**Smoothing (daily granularity only):**

- Raw: no smoothing.
- 7-day average: trailing 7-day moving average. Partial windows are allowed so the line starts from day 1.
- 28-day average: trailing 28-day moving average. Same partial-window behavior.

## Known Limitations & Caveats

**For LLMs: read these before making any claim about the data. Getting any of these wrong produces a hallucinated insight.**

**1. User deduplication varies by scope.** The scorecard "Organic users" and the MTD card are true GA4 deduplicated totals (queried for the exact range in a single call). The page table, section table, and country table sum per-row user counts, which inflates the total because a user visiting multiple pages/sections/countries counts once per row. The sum of section users will ALWAYS be higher than the scorecard total. This is not a bug; it is how GA4's page-path dimension works.

**2. The rolling 28-day hero chart's GA4 users line is a trend indicator, not an exact total.** It sums 28 daily unique-user counts. A user visiting on 5 of those 28 days counts 5 times. Use it only for direction (up/down/flat). For an accurate number, use the scorecard, the MTD card, or the all-time history chart (which queries GA4 for true monthly dedup).

**3. GSC query-level clicks never sum to the site total.** Google anonymizes very low-volume queries (search terms that appear rarely). These anonymized queries are excluded from query-level data but included in site-level totals. So if you sum all query-level clicks, the total will be lower than the site-level click total. The gap is typically 10 to 20% and is entirely normal.

**4. Average position is an impression-weighted average, not a rank.** If a page appears at position 3 for one query (1,000 impressions) and position 50 for another query (10 impressions), the average position is \~3.5, heavily weighted toward the high-impression query. This is correct behavior: the average reflects where most users actually see the page. But it is not the same as "this page ranks at position 3.5" for any specific query.

**5. The channel picker filters every GA4 number to exactly the channels picked** (fixed Dec 2026; before that, any selection other than Organic Search alone silently showed all channels). Users, sessions, pages, sections, countries, the month-to-date card and the all-time history all follow it. Search Console numbers are always Google Search only, whatever is picked.

**6. Data freshness: the last 3 days are always excluded.** If today is December 9, the most recent data is December 6. The last 2 to 3 days of GA4 and GSC data are always artificially low because Google hasn't finished processing them. The tool excludes them to prevent misleading end-of-range dips.

**7. GSC retains only \~16 months of data.** Data older than approximately 16 months is permanently deleted by Google. The all-time history chart shows GSC data going back \~16 months and GA4 data going back to property creation. The two may start at different dates.

**8. Striking distance click estimates assume 10% CTR for top-3 positions.** This is a standard benchmark for traditional SERPs without AI Overviews. Pages where Google shows an AI Overview above the organic results will see real CTR closer to 3 to 5%. The estimate is for prioritization, not prediction.

**9. CTR optimization suggestions are position-based heuristics.** Position < 5 means the page ranks well so the meta title/description is likely the issue. Position 5 to 10 means both content and snippet need work. Position 11+ means the content itself needs to be stronger. These are starting points, not diagnoses.

**11. Search Console logging issue (13 May 2025 – 27 Apr 2026).** Impressions, and therefore CTR and average position, are unreliable in this window; clicks are fine. The tool shows a warning whenever the current or comparison period touches it. Do not draw conclusions from impression, CTR or position changes across it (this also affects "same period last year" comparisons until late April 2027).

**12. Ended conferences are not opportunities.** Conference pages are recreated every year, and an event page's traffic falls once the event is over. The tool labels conference pages (Ended event / Upcoming event / Speaker page) from `data/conference_events.csv` and leaves ended events out of every Opportunities list and out of the Overview summary's "biggest drop". A conference slug not in that file is treated as ended if it starts or ends with a past year. Refresh the file from the CMS export when new conferences are published.

**13. Tables on screen are capped; exports are not.** Pages tab: first 100 pages. Keyword Deep Dive: first 1,000 queries (styling more cells is blocked by pandas). What moved: first 200 pages. Each table says "Showing X of Y"; its export contains every row.

**14. Google AI-answer data is limited.** The AI Search tab and the AI lists use Search Console's `generativeAi` scope: clicks, impressions and CTR for AI Overviews and AI Mode **combined**, from **18 May 2026**, by date, page, country and device. Google gives no queries (they can't be grouped or filtered by query), no average position and no AI Overviews vs AI Mode split. "Regular results" = all Google results minus AI answers; because Google counts a site once per search even when it appears in both, this split is a close estimate. Date ranges that start before 18 May 2026 are cut to that day on the AI tab, and comparisons are turned off when either period would be incomplete.

**10. Branded terms are detected by keyword matching, not by Google's entity detection.** The tool marks a query as "branded" if it contains any of: binaytara, binay tara, the cancer news, oncoblast, ijccd, binaytara foundation. A query like "binaytara research grants" is branded; "cancer research grants" is not.

## Tab-by-Tab Reference

### Overview Tab

**Summary (top of the tab):** a short plain-English readout: users and Google clicks with their change, average position (better/worse), the biggest gaining and declining page (ended conferences excluded), and how many users ended conference pages lost (expected).

**Headline numbers:** 5 metrics for the current period with change vs comparison period. Clicks, impressions, CTR, and avg position come from GSC (Google only). Users come from GA4 for the picked channels (true dedup). With sections chosen, all five follow the section filter. Average position uses inverted delta coloring (a decrease is green because lower position = higher ranking).

**Traffic by channel:** every GA4 channel group with users, sessions, share of each and change vs the comparison period; channels picked in the sidebar are marked ✓. Follows dates, comparison and sections.

**All-time traffic history (expandable):** Monthly bars going back to GA4 property creation (users) and \~16 months (GSC clicks). GA4 bars use the `yearMonth` dimension for true monthly dedup. GSC bars sum daily clicks per calendar month (accurate because clicks are additive). Loaded on expand to save API calls.

**Rolling 28-day hero chart:** GSC clicks (accurate rolling sum) and GA4 users (trend only, runs higher than true dedup). Begins 27 days after range start.

**Exact trend chart:** Raw daily/weekly/monthly values with optional smoothing. Respects the granularity and smoothing toggles. This is where you see exact day-by-day movement.

**What moved:** A full sortable table of every page that gained or lost users between the current and comparison periods, with an Event column for conference pages. Sortable by biggest growth first, biggest decline first, or biggest absolute change. Includes summary badges (count of growing/declining/stable pages and total user change). Downloadable as Excel. Below the table: a drill-down selector for declining pages that loads the specific GSC queries that page lost clicks on.

**Sections (collapsed panel):** one line per section, switchable between GA4 users and Google clicks, each fetched via an API-level page-path filter (\~180 rows per section). Main Site is computed as the total minus all named sections.

**Section summary table:** Users, clicks, and share % per section. User counts are page-sums (see caveat #1 in Known Limitations). Includes how-to-verify caption.

**Geography (collapsed panel):** Country-level GA4 users for the picked channels with share % and change, top 15 shown, sorted by user count.

Long method notes sit in "ℹ️ How this is calculated" panels under each chart.

API calls on this tab: \~12 to 16 (2 for scorecards, 1 for GSC daily, 1 to 2 for GA4 daily, 2 for page summaries, 5 for section GA4 daily, 5 for section GSC daily, 1 to 2 for country).

---

### Search Performance Tab

**Scorecards:** Clicks, impressions, CTR, avg position (all GSC, Google only) with change vs comparison.

**Which lever moved:** A readout identifying the biggest mover (impressions, CTR, or position) with a plain-language sentence and a table showing all four metrics side by side.

**Trends over time:** Three sub-tabs: Clicks & impressions (two stacked charts sharing the date axis), CTR (% format), and Average position (inverted axis: position 1 at top). Uses impression-weighted resampling for CTR and position.

**Position buckets:** Bar chart showing how many queries fall in each position band (1 to 3, 4 to 10, 11 to 20, 21 to 50, 51+), current vs previous period. An expandable section loads the position-bucket trend over time (limited to 60-day ranges to avoid memory issues).

**Branded vs non-branded:** Pie chart and table splitting clicks into branded (queries containing binaytara, oncoblast, ijccd, etc.) and non-branded. Non-branded growth is the clearest signal of new organic reach.

**Device split:** Clicks by device (Desktop, Mobile, Tablet) with share % and change.

API calls: \~8 to 10.

---

### AI Search Tab

Google's AI answers (AI Overviews + AI Mode) next to the regular Google results. See Known Limitation 14 for what the data can and cannot show.

**At a glance:** a plain-English sentence plus 4 numbers: clicks from AI answers, share of Google clicks from AI, AI answer CTR (regular-results CTR in the tooltip), and times shown in AI answers, each with its change.

**AI answers vs regular results over time:** clicks from AI answers and from regular results (top chart) and AI's share of Google clicks (bottom chart), following the granularity and smoothing controls. Colours: orange = AI answers, blue = regular results (checked to be colour-blind safe).

**Do AI answers and organic traffic move together?** Weekly totals (full Monday–Sunday weeks only) of AI clicks, regular clicks and GA4 users for the sidebar channels, indexed to the first week = 100 so they share one axis. A table gives Pearson r for each pair on weekly totals (shared trend) and on week-to-week % changes (the better test of whether they react to the same things), with a plain-English reading: 0.6+ strong, 0.3–0.6 moderate, below 0.3 weak. Needs at least 8 full weeks. Correlation is not causation, and one holiday week can shift r.

**Where the change in Google clicks came from:** the change in Google clicks split into AI answers and regular results (needs a comparison period from 18 May 2026 on).

**By section:** Google clicks, AI clicks, % of clicks from AI, AI CTR, regular CTR and their changes, per section (sums of page rows).

**Pages in Google AI answers:** a page table with views: all pages in AI answers; AI-dependent (50%+ of 50+ Google clicks from AI); cited, rarely clicked (1,000+ AI impressions, AI CTR under 0.5%); ranks (position ≤ 10, 1,000+ impressions) but not in AI answers; AI clicks up while regular clicks fell; AI clicks down. First 500 shown; export has all.

**How each page's AI and regular clicks moved:** for pages with 20+ Google clicks in either period, counts per direction (both up, AI up/regular down, etc.), a scatter of the two changes, and a rank correlation.

**By device and country:** AI clicks, impressions, CTR and % of clicks from AI (whole site).

**Section filter:** the charts follow one named section (via a Search Console "page contains" filter); with Main Site or several sections they show the whole site and say so. Tables follow the section filter.

API calls: \~8 to 12 (site or section daily all-results and AI for both periods, GA4 daily for both periods, page summaries all-results and AI for both periods, device and country).

---

### Pages Tab

**Page performance table:** Every page from either period with users, sessions, clicks, impressions, CTR (shown in %), avg position, change, % change, a signal label (Growing/Declining/Stable/New/Lost) and an Event label for conference pages. Pages that fell to 0 users are kept (signal Lost). Default sort: biggest growth first. Searchable by path. First 100 shown; export has all.

**Page trend (on demand):** Select any page, click "Load page trend," and it fetches that one page's daily GA4 users and GSC clicks/impressions. One lightweight API call per source (\~180 rows). An expander below shows the page's GSC queries.

API calls: 3 (page traffic current + previous + GSC summary), plus 2 on-demand per page trend.

---

### Keyword Deep Dive Tab

Select a page; the tool fetches its GSC queries for both periods and computes New/Lost/Retained status per query. The table shows the first 1,000 queries (lost first, biggest click drop first); the export has every query. Shows click and impression changes, position changes, and a position-bucket distribution for retained queries. All data is from GSC (Google Search only).

API calls: 2 on-demand (current + previous period queries for the selected page).

---

### Opportunities Tab

**CTR optimization candidates:** Pages with high impressions (100+) but low CTR (< 2%). Each row includes a position-based suggestion explaining why the CTR is low and what to do about it.

**Striking distance pages:** Pages ranking in positions 11 to 20 (selectable band) with 50+ impressions. Shows estimated clicks if the page moved to top 3 (at 10% CTR, with a caveat about AI Overviews reducing real CTR).

**Declining pages:** pages that lost more than 15% of users (20+ users before), including pages that fell to 0. "Likely cause" compares the page's Search Console numbers in both periods: dropped out of Google → ranking drop (3+ positions) → fewer impressions (−30%+) → lower CTR (−30%+) → Google clicks steady (loss came from other engines or channels).

**Growing content:** pages with more than 25% user growth and 30+ users now.

**Google AI answer opportunities:** three lists from the AI data (see the AI Search tab): cited but rarely clicked, AI-dependent, and ranks well but not cited, each with what to do. Top 30 each.

**Competing pages (keyword cannibalization):** pairs of our own pages that Google shows for the same searches (`data/competing.py`). A pair is listed when the pages share 5+ searches that make up 20%+ of **each** page's impressions, with 300+ impressions each. Estimated clicks lost = for each shared search, the clicks the weaker page's impressions would have earned at the stronger page's CTR, minus the clicks it got; 30+ is "Act", less is "Watch". Left out: branded searches (and misspellings of Binaytara), searches over 10 words (mostly AI-style prompts), pages about people, PDFs, other subdomains and ended conferences. The period is always the last 13 full weeks (ending on a Sunday), not the sidebar dates. The thresholds are our own choice (`COMPETE_*` in `config.py`) and the click estimate is rough: read both pages before merging anything. Only the finished pairs are saved, so Google is asked (about 12 calls) once a week.

When the comparison period is from 18 May 2026 on, **Declining pages** also shows how the page's Google clicks changed in AI answers vs regular results.

**Ended conferences are left out of all these lists** (see Known Limitation 12); a note at the top says how many were hidden. Upcoming conferences, OncoBlast courses and speaker pages stay in.

API calls: 4 (GA4 pages and GSC page summary, for both periods; cached and shared with other tabs). Competing pages adds about 12, once a week.

### Bing Tab

Source: Bing Webmaster Tools API (secret `bing_api_key`), merged with the copy kept in the Google Sheet (secret `data_sheet_id`, tabs `bing_daily`, `bing_queries`, `bing_pages`, `bing_crawl`). Bing keeps about 8 months; the Sheet keeps everything ever collected.

- **Daily** site clicks and impressions (`GetRankAndTrafficStats`). **Bing share of search clicks** = Bing clicks ÷ (Bing clicks + Google Search Console clicks) for the same dates.
- **Weekly** page and query rows (`GetPageStats`, `GetQueryStats`): Bing lists only its top ~50–100 pages and 100 queries per week. Each row is dated on the **last** day of its week (a Friday), so the week labelled 11 Dec covers 5–11 Dec. A week counts in a date range when its last day is inside the range.
- **By template:** Bing page rows are grouped with the same templates as the UX tab and compared with Google clicks for the same template. Average position is weighted by impressions.
- **Almost there on Bing:** unbranded queries with average impression position 4–15 and 30+ impressions in the range.
- **Crawl and index** (`GetCrawlStats`): pages crawled, pages in Bing's index, 4xx/5xx per day.
- Bing gives no device or country split. Bing visitors by device come from Clarity (traffic source "bing").

**Copilot / Bing AI citations:** Bing's AI Performance report has no API. Upload its CSV export in the Bing tab; rows are merged into the Sheet tab `bing_ai_citations` (exact duplicates dropped), so history grows with each upload. If the file has a date column, the numeric columns are charted for the sidebar range.

### AI Advice Tab

On request ("Get ...'s suggestions"), `data/advisor.py` builds a text digest of this dashboard's numbers for the sidebar's dates, channels and sections: site totals, section users, the biggest falling and growing pages (ended conferences excluded), unbranded Google queries at position 4–15 and top-5 queries with the lowest CTR, Google AI-answer share and top pages, Bing totals by template, and Clarity template/device rates with their 95% flags. Only aggregated analytics are sent (paths, queries, counts). The tab shows the exact digest under "Data sent to Claude".

- Model `claude-opus-5-5`, effort `high`, streamed. Server-side refusal fallbacks are on (`fallbacks="default"`). The digest is prompt-cached, so follow-up questions about the same digest cost less.
- The system prompt makes Claude cite the numbers behind every action, never treat ended conferences as targets, ignore impression changes inside the GSC logging issue window, and never act on "not enough data" groups.
- Secret `anthropic_api_key` (an Anthropic API key, billed per use; a claude.ai subscription does not cover it). Each run shows its token count and approximate cost (a typical run is a few US cents to about US$0.30). At most 15 requests per hour per app instance.
- Every answer is saved to the Sheet tab `claude_suggestions` (date, range, channels, sections, focus, question, answer) and the last 5 are shown in the tab.
- **Which AI:** Google Gemini if the secret `gemini_api_key` is set (free tier from aistudio.google.com; model from secret `gemini_model`, default `gemini-2.5-flash`, and if Google retires that name the newest stable "flash" model is picked automatically). Claude if `anthropic_api_key` is set; Claude wins if both are. On Gemini's free tier, Google may use what is sent to improve its products; only aggregated analytics are sent. Free-tier limits are per minute and per day; when used up, the tab says so.

### UX (Clarity) Tab

Source: Microsoft Clarity Data Export API (secret `clarity_api_token`, created by a Clarity admin). The API only returns the last 1–3 days (UTC, counted back from the moment of the call), 10 calls per project per day, 1,000 rows per call. So `collector.py` saves each collection to the Google Sheet:

| Sheet tab | Contents |
|---|---|
| `clarity_runs` | One row per collection: period (UTC), days, calls, sessions, status, hours missed before it |
| `clarity_template_device` | Page template × device, built from **all** page rows (and template × "All devices") |
| `clarity_url` | Pages with 5+ sessions in the collection |
| `clarity_channel_device`, `clarity_source_device` | Channel × device, traffic source × device |

**Collection schedule:** every day (`CLARITY_COLLECT_EVERY_DAYS = 1`), 4 API calls each. Checked on live data (16 Dec 2026): one day of page × device data is already ~800 rows and every API answer is cut at 1,000 rows (the rows cut are not the smallest ones), so 2–3 day windows would silently lose pages. Each collection asks for the whole days since the previous one (rounded, max 3; a run up to 2 hours early still counts as due), so windows overlap by at most ~2 hours and nothing is counted twice in practice. If more than 3 days pass, the missing hours are lost and shown as a gap. Any non-Traffic block that hits the 1,000-row cap is recorded in `clarity_runs.hit_1000_row_cap`.

**Sessions:** taken from the problem-metric blocks (`sessionsCount`), which list every page; Clarity's "Traffic" block is padded with 0-session bot rows and cut at 1,000 rows (where both exist the counts are identical). Active time and total time are **seconds per session** (averages), so they are weighted by sessions.

**Dates:** Clarity has no reporting delay. When the sidebar range ends on the newest GA4/Search Console day (today minus 3), the UX tab and the Claude digest include Clarity collections up to today. It runs from the GitHub Actions job `.github/workflows/collect.yml` (daily, it checks if due) and, as a safety net, in a background thread whenever someone opens the dashboard (checked at most every 30 minutes).

**Sample size:** collecting more often does not change the sample. The tab combines every collection whose period overlaps the chosen date range, so a 28-day range uses about 14 collections. Rates (scroll depth, active time, % of sessions with rage clicks, dead clicks, quick backs, excessive scrolling, script errors, error clicks) are averaged **weighted by sessions**. A template, device or page is flagged "worse than site average" only when (a) it has at least 200 sessions (30 for single pages), and (b) the lower end of its 95% Wilson confidence interval is above the site-wide rate. Smaller groups show "not enough data". Device gaps use the same test: the worse device's interval must lie entirely above the better device's.

**Fix first:** pages with a flagged problem, sorted by Google clicks for the range (most search visitors affected first). Ended conferences are excluded. **AI assistants:** Clarity traffic sources matching ChatGPT/OpenAI, Perplexity, Copilot, Gemini, Claude, DeepSeek, You.com or Meta AI.

Caveats: Clarity's time windows are UTC and rolling, so they do not line up exactly with the GA4/GSC calendar days in the sidebar. Clarity URLs are normalised the same way as GA4 paths (lowercase, no query string or trailing slash).

## Search Console Monthly Archive (Google Sheet)

Search Console keeps 16 months. `collector.py` (daily GitHub Action, or the app in the background) calls `data/gsc_archive.py`, which writes every complete month (last day at least 4 days old) that is not yet in the Sheet. The dashboard does not read these tabs; they are for analysis in the Sheet or after download. The Sheet's `README` tab describes every column.

| Tab | One row per | Notes |
|---|---|---|
| `gsc_monthly_site` | month x device, plus "All devices" | days_with_data, AI-answer clicks/impressions (from 2026-05-18), note (logging issue, partial month) |
| `gsc_monthly_pages` | month x page | full URL, host, section and template (binaytara.org only); AI-answer columns |
| `gsc_monthly_queries` | month x query | only queries with 1+ click or 10+ impressions; branded Yes/No |
| `gsc_monthly_countries` | month x country | |

- The "All devices" row is written last and marks a month as done; a month whose rows exist without it (an interrupted run) is removed and rewritten on the next run.
- Combining months: sum clicks and impressions; CTR = clicks / impressions; position = impression-weighted average.
- Size: about 1.7 million cells a year (pages ~6,000 and queries ~10,000 per month). A Google Sheet holds 10 million cells, counting empty grid columns, so every tab is trimmed to its header's width. Start a second Sheet in a few years when it nears the limit.

## Speed and Storage (v3.7)

- **Lazy tabs:** `st.tabs(..., key="main_tab", on_change="rerun")`; only the tab whose `.open` is true runs. Measured on the 7-day default: first load after a restart 39 s → about 15–23 s; later loads 22 s → 13 s.
- **Answer store, two levels:** `data/store.py` (disk, wiped by a Streamlit Cloud reboot) and `data/sheet_cache.py` (hidden Sheet tab `_app_cache`: key, kind, saved_utc, part, parts, data = gzip+base64 split into 45,000-character cells). The tab is read in one request per app process; new answers are appended by a background thread in batches. Over ~20 MB the tab is emptied and refills. Errors switch it off for 10 minutes; the app then calls Google as before. Only app.py enables it, so the collector and the Search Console archive never write there.
- **Bing tabs:** each run appends rows that are at least 3 days old and not yet stored (Bing's top ~100 per week differs slightly between calls, so coverage grows). If stored rows from the last 10 days differ from Bing's numbers, the tab is rewritten.
- **Safe rewrite (`sheets.replace_tab`):** new rows are written over the old ones, then the leftover tail is cleared and the grid trimmed, so a failure never leaves a tab empty.
- **Grid size:** new tabs are created 2 rows high and as wide as their header; appends add exact rows. `sheets.fit_all()` trimmed the older tabs once (2.0M → 1.67M cells).

## Data Quality Guarantees (v3.7)

- **Saved answers are exact copies.** Only answers whose dates are final (5+ days old) are saved, as lossless JSON (gzip + base64 in the Sheet). They expire after `STORE_MAX_AGE_DAYS` = 7 days, so a later correction by Google appears within a week. Verified 16 Dec 2026: 35 answers / 172,725 rows identical on disk, in the Sheet copy and fresh from Google.
- **Same data, same screen.** Tables cut to a top N break ties by a fixed order (impressions change, then query text), so two page loads always show the same rows. Verified: every metric and table (67 for 7 days, 69 for 3 months) identical across two separate app runs. "Queries that gained clicks" now lists the biggest gains first.
- **Bing:** weeks already saved come only from the Sheet (Bing's top-100 differs slightly per call); live data is used only for newer dates. Verified: 25,134 stored values equal Bing's live values.
- **Search Console archive:** CTR and position are stored at full precision. Verified: 162,624 values in three sample months equal Google's answers, no missing or extra rows.

## Export: Full Data Download

The "Generate full export" button at the bottom of the dashboard produces a single .xlsx Excel file containing up to 16 sheets. Every sheet has a metadata header in row 1 (date range, channels, generation date). Here is what each sheet contains:

| Sheet name | Contents | Row count | Key columns | Notes for LLMs |
| --- | --- | --- | --- | --- |
| Daily Organic Users | GA4 daily site-wide organic traffic | \~90 to 365 rows (one per day) | date, totalUsers, sessions, newUsers, screenPageViews | totalUsers here is per-day dedup. Do NOT sum to get a range total (use the scorecard number instead). Safe to chart as a time series. |
| Daily Total Users | GA4 daily site-wide all-channel traffic | Same as above | Same columns | Always included. |
| Daily Users (sel channels) | GA4 daily traffic for exactly the channels picked in the sidebar | Same as above | Same columns | Only present when the selection is not just Organic Search. |
| Daily GSC Totals | GSC daily site-wide Google Search performance | \~90 to 365 rows | date, clicks, impressions, ctr, position | Clicks and impressions CAN be summed across days. CTR and position must be recomputed as weighted averages, never averaged. |
| AI vs Regular Daily | Google clicks/impressions per day: all results, AI answers (AI Overviews + AI Mode) and regular results, plus AI share of clicks | One row per day from 18 May 2026 | date, clicks_all, impr_all, clicks_ai, impr_ai, clicks_regular, impr_regular, ai_click_share | Regular = all − AI (close estimate). Sum clicks/impressions; recompute shares from sums. |
| AI Pages | Per page: all, AI and regular clicks/impressions, AI and regular CTR, share of clicks from AI, flags, and (with a comparison) AI/regular click changes and movement | Pages with AI data or a flag | page_path, section, ai_clicks, ai_impressions, ai_ctr, regular_clicks, ai_click_share, flags | CTR columns are fractions (0.015 = 1.5%). No position for AI answers. |
| Page Performance | Every page from either period with GA4 users (picked channels) + GSC metrics joined | \~3,000 to 6,000 rows | page\_path, section, users\_current, sessions\_current, users\_previous, users\_change, users\_pct\_change (in %), signal, gsc\_clicks, gsc\_impressions, gsc\_ctr (fraction), gsc\_position, event | Sorted by users\_change ascending (biggest declines first). Pages that fell to 0 users are included (signal "Lost"). event = Ended event / Upcoming event / Speaker page for conference pages. Each page appears once. |
| Section Summary | Per-section aggregates | 5 rows (one per section) | section, users, sessions, pages, user\_share\_pct, note | Users = sum of per-page users (inflated; see the note column). |
| Section Daily GA4 | Daily GA4 organic users per section | \~180 rows per section × 5 sections | date, totalUsers, section | Each section fetched via API-level page-path filter. Per-day dedup within each section. |
| Section Daily GSC | Daily GSC clicks per section | \~180 rows per section × 4 named sections | date, clicks, impressions, ctr, position, section | Main Site is not included (GSC has no "everything except these paths" filter). |
| GSC Queries (top 5K) | Site-wide query performance for the current period | Up to 5,000 rows | query, clicks, impressions, ctr, position | Sorted by clicks descending. Anonymized low-volume queries are excluded by Google. |
| Device Split | Clicks by device type | 2 to 3 rows | device, clicks, impressions, ctr, position, click\_share\_pct | Desktop, Mobile, Tablet. |
| Country Traffic | GA4 users by country (picked channels) | \~100 to 200 rows | country, totalUsers, sessions, user\_share\_pct | Per-country dedup by GA4. Sum of all countries will exceed the site total (a user in two countries counts twice). |
| Channel Breakdown | Every GA4 channel group for the current (and previous) period | \~5 to 15 rows | In sidebar, Channel, Users, Users share %, Prev users, Users change, Users % change, Share change (pts), Sessions, Sessions share %, Prev sessions, Sessions change, Sessions % change | Channel users overlap (a person arriving through two channels is in both rows); sessions add up exactly. Follows the section filter. |
| Prev Period Pages | Previous-period page data for comparison | Same structure as Page Performance | Same columns minus change columns | Use this alongside Page Performance to compute your own deltas or identify pages that existed in the previous period but disappeared in the current one. |
| Prev Period Queries | Previous-period query data for comparison | Up to 5,000 rows | Same as GSC Queries | Match queries across the two sheets to find New, Lost, and Retained queries site-wide. |

**For LLMs receiving this file:** start by reading the "Page Performance" sheet to understand which pages drive traffic and which are declining. Cross-reference declining pages against "GSC Queries" to identify which search terms are losing clicks. Use "Section Daily GA4" and "Section Daily GSC" to see trends per content area. The "Prev Period" sheets let you compute your own before/after comparisons.

## Glossary

| Term | Definition |
| --- | --- |
| GA4 | Google Analytics 4: measures user behavior on the website after they arrive. Property ID: 468739074. |
| GSC | Google Search Console: measures search performance in Google Search results before the click. Site: sc-domain:binaytara.org. |
| Organic Search | Traffic from search engines (Google, Bing, Yahoo, DuckDuckGo, etc.). In GA4, this is the "Organic Search" channel group. In GSC, all data is Google Search only. |
| Total users / totalUsers | GA4's count of distinct people who visited in a date range. Deduplicated within the range: a user visiting 10 times = 1. NOT safe to sum across days or pages. |
| Clicks | GSC: the number of times someone clicked a Google Search result that led to binaytara.org. A plain count, not deduplicated. Safe to sum. |
| Impressions | GSC: the number of times a binaytara.org page appeared in Google Search results. One impression = one query appearance on one day. Safe to sum. |
| CTR (click-through rate) | Clicks ÷ impressions. The fraction of search appearances that resulted in a click. Must be recomputed (never averaged) when combining multiple rows. |
| Average position | The impression-weighted average ranking in Google Search. Position 1 = top of the page. Lower is better. It is an average across all query impressions, not a live rank. |
| Branded query | A search query containing binaytara, binay tara, the cancer news, oncoblast, ijccd, or binaytara foundation. |
| Non-branded query | A search query that does not contain any branded terms. Non-branded growth indicates new organic reach. |
| Striking distance | Pages ranking in positions 11 to 20 (page 2 of Google) with meaningful impressions. Small improvements could move them to page 1. |
| Section | One of five content areas: TCN (/cancernews), Journal (/journal), Conferences (/projects/conferences), OncoBlast (/projects/oncoblast), or Main Site (everything else). |
| Deduplication / dedup | GA4's process of counting each person only once within a date range. A user visiting 5 times in a month = 1 unique user. |
| Impression-weighted average | A calculation where each data point's contribution is proportional to its impressions. Used for CTR and position to prevent low-traffic queries from skewing the average. |
| Rolling 28-day total | Each chart point = the sum of the previous 28 daily values. For clicks: accurate. For users: inflated because daily unique users are summed. |
| MTD | Month-to-date: from the 1st of the current month through today minus 3 days. |
| Data lag | The 2 to 3 day delay before GA4 and GSC finalize their data. The tool excludes the most recent 3 days. |
| AI Overview | A Google Search feature that shows an AI-generated answer above the organic results. Reduces CTR for pages below it. |
| Session | A single browsing visit. One user can generate many sessions. Sessions are event counts (safe to sum). |
| Engagement rate | GA4 metric: the fraction of sessions that lasted > 10 seconds, had a key event, or had 2+ page views. |
| Service account | The Google credentials the tool uses to access GA4 and GSC APIs. Stored only in Streamlit Cloud secrets (`[gcp_service_account]`), never in this repository. |
| Streamlit | The Python framework the tool is built on. Deployed on Streamlit Community Cloud (free plan, 1 GB RAM). |
| .python-version | A file in the repo root that pins the Python version to 3.11 for stability. |
