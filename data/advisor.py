"""
Binaytara SEO Monitor — data digest + AI call for the "AI advice" tab.

build_digest() turns the dashboard's own numbers (same fetchers, same caches, same
filters) into compact text tables. Only aggregated site analytics are sent: page paths,
search queries and counts, never anything about individual visitors.

stream_answer() streams the answer from whichever AI has a key in Secrets:
  - Claude: `anthropic_api_key` (env ANTHROPIC_API_KEY). Billed per use by Anthropic;
    a typical run costs a few US cents to about US$0.30.
  - Google Gemini: `gemini_api_key` (env GEMINI_API_KEY), from aistudio.google.com.
    The free tier costs nothing; Google may use what is sent on the free tier to improve
    its products (only aggregated analytics are sent). Model: secret `gemini_model`,
    default GEMINI_MODEL.
If both keys are set, Claude is used.
"""
import pandas as pd

from auth import get_secret
from config import BRANDED_TERMS

MODEL = "claude-opus-5-5"
GEMINI_MODEL = "gemini-2.5-flash"


class AdvisorError(Exception):
    """A problem the tab shows to the user as is (bad key, quota, busy...)."""
MAX_DIGEST_CHARS = 60_000

SYSTEM = """You are a senior SEO and web analytics advisor for the Binaytara Foundation (binaytara.org),
a US nonprofit in cancer care and oncology education. Site sections: TCN = The Cancer News
(/cancernews, patient- and clinician-facing articles), Journal (/journal, the IJCCD journal),
Conferences (/projects/conferences, oncology/hematology meetings, recreated each year; speaker
pages under /speakers), OncoBlast (/projects/oncoblast, on-demand CME courses), and the main site
(about, donate, grants, news).

You receive a digest of the dashboard's real data for one date range, compared with a previous
period. Work only from that digest.

Rules:
- Every recommendation must cite the specific numbers from the digest that support it
  (page path, clicks, users, position, % change, sessions...). Never invent data, pages or causes;
  if a cause is a hypothesis, say so and say how to check it.
- Conferences that have already ended are never optimization targets: falling traffic on them is
  expected. Treat upcoming conferences as high priority because they have a deadline.
- Google Search Console impressions, CTR and position are unreliable between 13 May 2025 and
  27 Apr 2026 (a Google logging issue); clicks are fine. Do not draw conclusions from impression
  changes that touch that window.
- UX (Clarity) flags in the digest already passed a 95% confidence test with enough sessions;
  anything marked "not enough data" must not drive a recommendation.
- Prefer fixes at the template level (one change helps every page of that type) over single pages,
  unless a single page carries a lot of traffic.
- Be concise and practical. The reader is the foundation's SEO lead.

Answer in this structure (Markdown):
1. **What changed** - 3-5 bullets, the most important movements with numbers.
2. **Top actions** - a numbered list of at most 7, ordered by expected impact. For each: the
   action, the page(s)/template, the evidence, expected impact (High/Medium/Low), effort
   (S/M/L), and how to measure success in this dashboard.
3. **Watch list** - things to monitor but not act on yet, and why.
4. **Data caveats** - only the ones that affect the actions above."""


def api_key():
    return get_secret("anthropic_api_key")


def gemini_key():
    return get_secret("gemini_api_key")


def provider():
    """'claude', 'gemini' or None."""
    return "claude" if api_key() else ("gemini" if gemini_key() else None)


def provider_name():
    return {"claude": "Claude", "gemini": "Gemini"}.get(provider(), "AI")


def configured():
    return provider() is not None


def _t(df, cols=None, n=20, floatfmt=1):
    """Compact pipe table for the prompt."""
    if df is None or df.empty:
        return "(no rows)"
    d = df[cols] if cols else df
    d = d.head(n).copy()
    for c in d.columns:
        if d[c].dtype.kind == "f":
            d[c] = d[c].round(floatfmt)
    return d.to_csv(index=False, sep="|")


def _pct(c, p):
    return "n/a" if not p else f"{(c - p) / p * 100:+.1f}%"


def build_digest(dates, traffic, section_filter, focus):
    """Markdown digest of the dashboard data for the chosen dates/channels/sections."""
    from data.ga4 import fetch_users_total_ga4, fetch_page_traffic
    from data.gsc import fetch_gsc_daily_totals, fetch_gsc_page_summary, fetch_gsc_query_totals
    from data.processing import compare_page_traffic, join_ga4_gsc, classify_template
    from data.conferences import add_event_label
    cs, ce, ps, pe = dates["curr_start"], dates["curr_end"], dates["prev_start"], dates["prev_end"]
    secs = "all sections" if (not section_filter or "All Sections" in section_filter) else ", ".join(section_filter)
    out = [f"# Digest: {cs} to {ce}, compared with {ps} to {pe}",
           f"GA4 channels: {', '.join(traffic) if isinstance(traffic, tuple) else traffic}. Sections: {secs}.",
           f"User's focus for this run: {', '.join(focus)}."]
    notes = []

    def block(title, fn):
        try:
            txt = fn()
            if txt:
                out.append(f"\n## {title}\n{txt}")
        except Exception as e:
            notes.append(f"{title}: not available ({str(e)[:120]})")

    def totals():
        u, up = fetch_users_total_ga4(cs, ce, traffic), fetch_users_total_ga4(ps, pe, traffic)
        g, gp = fetch_gsc_daily_totals(cs, ce), fetch_gsc_daily_totals(ps, pe)
        gc, gpc = float(g["clicks"].sum()), float(gp["clicks"].sum())
        gi, gpi = float(g["impressions"].sum()), float(gp["impressions"].sum())
        return (f"GA4 users (deduplicated): {u:,} vs {up:,} ({_pct(u, up)})\n"
                f"Google clicks: {gc:,.0f} vs {gpc:,.0f} ({_pct(gc, gpc)})\n"
                f"Google impressions: {gi:,.0f} vs {gpi:,.0f} ({_pct(gi, gpi)})")
    block("Site totals", totals)

    pages = {}

    def page_tables():
        pc, pp = fetch_page_traffic(cs, ce, traffic), fetch_page_traffic(ps, pe, traffic)
        j = join_ga4_gsc(compare_page_traffic(pc, pp), fetch_gsc_page_summary(cs, ce))
        if section_filter and "All Sections" not in section_filter and "section" in j.columns:
            j = j[j["section"].isin(section_filter)]
        j = add_event_label(j, col="event")
        j["template"] = j["page_path"].map(classify_template)
        pages["j"] = j
        sec = j.groupby("section", as_index=False)[["users_current", "users_previous"]].sum() \
            if {"users_current", "users_previous"} <= set(j.columns) else pd.DataFrame()
        if not sec.empty:
            sec["change_%"] = (sec["users_current"] / sec["users_previous"].where(sec["users_previous"] > 0) - 1) * 100
        cols = [c for c in ["page_path", "template", "event", "users_current", "users_previous", "users_change",
                            "gsc_clicks", "gsc_impressions", "gsc_position"] if c in j.columns]
        live = j[j["event"] != "Ended event"]
        dec = live.sort_values("users_change").head(15) if "users_change" in j.columns else live.head(0)
        gro = live.sort_values("users_change", ascending=False).head(10) if "users_change" in j.columns else live.head(0)
        return ("Section users (sum of page users; a visitor of 2 pages counts twice):\n" + _t(sec) +
                "\n\nBiggest falls (ended conferences excluded; users = GA4 users of the picked channels; "
                "gsc_* = Google, current period):\n" + _t(dec, cols) +
                "\n\nBiggest gains:\n" + _t(gro, cols))
    block("Sections and pages", page_tables)

    def queries():
        q = fetch_gsc_query_totals(cs, ce)
        if q.empty:
            return ""
        q = q[~q["query"].str.lower().str.contains("|".join(BRANDED_TERMS), regex=True, na=False)]
        sd = q[q["position"].between(4, 15) & (q["impressions"] >= 100)].sort_values("impressions", ascending=False)
        lowctr = q[(q["position"] <= 5) & (q["impressions"] >= 300)].assign(ctr_pct=lambda d: d["ctr"] * 100) \
            .sort_values("ctr_pct").head(15)
        return ("Unbranded queries at position 4-15 with 100+ impressions (closest wins):\n" +
                _t(sd, ["query", "clicks", "impressions", "position"], 25) +
                "\n\nUnbranded top-5 queries with the lowest CTR (title/snippet problems):\n" +
                _t(lowctr, ["query", "clicks", "impressions", "ctr_pct", "position"], 15))
    block("Google search queries", queries)

    def ai_search():
        from data.ai import ai_window
        from data.gsc import fetch_gsc_ai_daily, fetch_gsc_ai_page_summary
        w = ai_window(cs, ce)
        if not w:
            return ""
        a_s, a_e, _ = w
        ai = fetch_gsc_ai_daily(a_s, a_e)
        allc = fetch_gsc_daily_totals(a_s, a_e)
        ac, tc = float(ai["clicks"].sum()), float(allc["clicks"].sum())
        ap = fetch_gsc_ai_page_summary(a_s, a_e).sort_values("ai_clicks", ascending=False)
        return (f"Clicks from Google AI answers (AI Overviews + AI Mode): {ac:,.0f} of {tc:,.0f} Google clicks "
                f"({ac / tc * 100 if tc else 0:.1f}%), {a_s} to {a_e}.\nTop pages in AI answers:\n" +
                _t(ap, ["page", "ai_clicks", "ai_impressions"], 12))
    block("Google AI answers", ai_search)

    def bing_block():
        from data import bing
        if not bing.configured():
            return ""
        d = bing.load("daily")
        cur = d[(d["date"] >= pd.Timestamp(cs)) & (d["date"] <= pd.Timestamp(ce))]
        prv = d[(d["date"] >= pd.Timestamp(ps)) & (d["date"] <= pd.Timestamp(pe))]
        p = bing.load("pages")
        p = p[(p["week_end"] >= pd.Timestamp(cs)) & (p["week_end"] <= pd.Timestamp(ce))].copy()
        p["template"] = p["page"].map(classify_template)
        tg = p.groupby("template", as_index=False)[["clicks", "impressions"]].sum().sort_values("clicks", ascending=False)
        c = d.tail(1)
        crawl = bing.load("crawl")
        idx = f"Pages in Bing index (latest): {int(crawl.iloc[-1]['in_index']):,}" if not crawl.empty else ""
        return (f"Bing clicks {cur['clicks'].sum():,.0f} vs {prv['clicks'].sum():,.0f} "
                f"({_pct(cur['clicks'].sum(), prv['clicks'].sum())}). {idx}\nBing clicks by template "
                "(top weekly pages only):\n" + _t(tg, n=12))
    block("Bing", bing_block)

    def clarity_block():
        from data import clarity
        from tabs.clarity import _load_all, _pick_runs, _rows
        from config import CLARITY_MIN_SESSIONS
        data = _load_all()
        runs = _pick_runs(data["clarity_runs"], cs, ce)
        if runs.empty:
            return "No Clarity collections in this range."
        t = _rows(data["clarity_template_device"], runs["run_id"])
        if section_filter and "All Sections" not in section_filter:
            t = t[t["section"].isin(section_filter)]
        allr = clarity.aggregate(t[t["Device"] == "All devices"], ["template"])
        base = {c: (allr[c] * allr["sessions"]).sum() / allr.loc[allr[c].notna(), "sessions"].sum()
                for c in clarity.issue_cols(allr) if allr.loc[allr[c].notna(), "sessions"].sum() > 0}
        allr = clarity.flag_issues(allr, base, CLARITY_MIN_SESSIONS)
        dev = clarity.aggregate(t[t["Device"] != "All devices"], ["template", "Device"])
        dev = dev[dev["sessions"] >= CLARITY_MIN_SESSIONS]
        keep = ["template", "sessions", "scroll_depth", "active_time"] + clarity.issue_cols(allr) + ["issues"]
        keepd = ["template", "Device", "sessions", "scroll_depth", "active_time"] + clarity.issue_cols(dev)
        return (f"{len(runs)} daily collections, {runs['num_days'].sum():.0f} days. Site averages: " +
                ", ".join(f"{k} {v:.1f}%" for k, v in base.items()) +
                "\nBy template (issues = clearly worse than site average at 95%):\n" +
                _t(allr, [c for c in keep if c in allr.columns], 15) +
                "\n\nBy template and device (200+ sessions only):\n" + _t(dev, [c for c in keepd if c in dev.columns], 30))
    block("UX from Microsoft Clarity (active time in seconds; issue columns = % of sessions)", clarity_block)

    if notes:
        out.append("\n## Not available in this run\n" + "\n".join(f"- {n}" for n in notes))
    text = "\n".join(out)
    if len(text) > MAX_DIGEST_CHARS:
        text = text[:MAX_DIGEST_CHARS] + "\n(digest truncated)"
    return text


def stream_answer(messages, digest, holder):
    """Stream the answer as text chunks. messages: [{"role": "user"|"assistant", "content": ...}].
    When done, holder["final"] = dict(model, stop ("ok", "refusal", "max_tokens"), in_tokens,
    out_tokens, cached_tokens, cost (US$ or None), content (to append to messages))."""
    if provider() == "gemini":
        yield from _stream_gemini(messages, digest, holder)
    else:
        yield from _stream_claude(messages, digest, holder)


# US$ per million tokens, Claude Opus 5.5 (input, output, cache write, cache read)
PRICE = {"in": 4.0, "out": 20.0, "cache_write": 5.0, "cache_read": 0.20}


def _stream_claude(messages, digest, holder):
    import anthropic
    client = anthropic.Anthropic(api_key=api_key(), max_retries=2, timeout=600)
    # The digest is the first user block and is cached, so follow-up questions about the
    # same digest are billed at the cache rate for it.
    first = {"role": "user", "content": [
        {"type": "text", "text": digest, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": messages[0]["content"]}]}
    msgs = [first] + messages[1:]
    try:
        with client.beta.messages.stream(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM,
            messages=msgs,
            output_config={"effort": "high"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",       # if the model declines, the API retries on a fallback model
        ) as stream:
            for text in stream.text_stream:
                yield text
            final = stream.get_final_message()
    except anthropic.AuthenticationError:
        raise AdvisorError("The Anthropic API key is not valid. Check `anthropic_api_key` in Secrets.")
    except anthropic.PermissionDeniedError:
        raise AdvisorError("The API key may not use this model, or the account has no credit left.")
    except anthropic.RateLimitError:
        raise AdvisorError("Claude is busy (rate limit). Try again in a minute.")
    except anthropic.APIStatusError as e:
        raise AdvisorError(f"Claude API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        raise AdvisorError("Could not reach the Claude API. Try again.")
    u = final.usage
    g = lambda k: getattr(u, k, 0) or 0
    cost = (g("input_tokens") * PRICE["in"] + g("output_tokens") * PRICE["out"] +
            g("cache_creation_input_tokens") * PRICE["cache_write"] +
            g("cache_read_input_tokens") * PRICE["cache_read"]) / 1e6
    holder["final"] = {
        "model": final.model, "in_tokens": g("input_tokens"), "out_tokens": g("output_tokens"),
        "cached_tokens": g("cache_read_input_tokens"), "cost": cost, "content": final.content,
        "stop": {"refusal": "refusal", "max_tokens": "max_tokens"}.get(final.stop_reason, "ok")}


def _gemini_candidates(client, first):
    """Configured model first, then the stable 'flash' models this key can use, newest first
    (free-tier availability differs by model and changes over time)."""
    names = []
    try:
        for m in client.models.list():
            acts = getattr(m, "supported_actions", None) or []
            n = (m.name or "").split("/")[-1]
            if "generateContent" in acts and "flash" in n and not any(
                    k in n for k in ("preview", "exp", "image", "tts", "live", "audio", "thinking")):
                names.append(n)
    except Exception:
        pass
    names = sorted(set(names), key=lambda n: ("lite" in n, [-int(x) if x.isdigit() else 0 for x in
                                                            n.replace("gemini-", "").replace("-", ".").split(".")]))
    return [first] + [n for n in names if n != first]


def _gemini_error(e):
    code = getattr(e, "code", None)
    msg = (getattr(e, "message", None) or str(e)).strip()
    return code, msg


def _try_next_model(code, msg):
    """Errors where another model may work: unknown model, or no free-tier quota for this one."""
    m = msg.lower()
    return code == 404 or (code == 429 and ("limit: 0" in m or "free_tier" in m or "free tier" in m)) \
        or (code in (400, 403) and "model" in m and "key" not in m)


def _stream_gemini(messages, digest, holder):
    from google import genai
    from google.genai import types, errors
    client = genai.Client(api_key=gemini_key())
    contents = []
    for i, m in enumerate(messages):
        text = m["content"] if isinstance(m["content"], str) else str(m["content"])
        if i == 0:
            text = digest + "\n\n" + text
        contents.append(types.Content(role="user" if m["role"] == "user" else "model",
                                      parts=[types.Part(text=text)]))
    cfg = types.GenerateContentConfig(system_instruction=SYSTEM, max_output_tokens=16000)
    first = get_secret("gemini_model") or GEMINI_MODEL
    parts, last, tried, candidates, model = [], None, [], None, first
    while True:
        tried.append(model)
        try:
            for chunk in client.models.generate_content_stream(model=model, contents=contents, config=cfg):
                last = chunk
                if chunk.text:
                    parts.append(chunk.text)
                    yield chunk.text
            break
        except errors.APIError as e:
            code, msg = _gemini_error(e)
            if not parts and _try_next_model(code, msg):
                if candidates is None:
                    candidates = _gemini_candidates(client, first)
                rest = [c for c in candidates if c not in tried]
                if rest and len(tried) < 6:
                    model = rest[0]
                    continue
            if code in (400, 401, 403) and ("api key" in msg.lower() or "api_key" in msg.lower()):
                raise AdvisorError("Google says the Gemini API key is not valid. Check `gemini_api_key` in "
                                   f"Secrets (no spaces or extra quotes).\n\nGoogle's message: {msg[:400]}")
            if code == 429:
                raise AdvisorError("Gemini's free-tier limit was reached (models tried: " + ", ".join(tried) +
                                   f"). Try again later.\n\nGoogle's message: {msg[:400]}")
            raise AdvisorError(f"Gemini API error {code} (models tried: {', '.join(tried)}).\n\n"
                               f"Google's message: {msg[:400]}")
        except AdvisorError:
            raise
        except Exception as e:
            raise AdvisorError(f"Could not reach Gemini: {type(e).__name__}: {str(e)[:400]}")
    stop = "ok"
    cand = (getattr(last, "candidates", None) or [None])[0] if last else None
    fr = str(getattr(cand, "finish_reason", "") or "") if cand else ""
    if "MAX_TOKENS" in fr:
        stop = "max_tokens"
    elif any(k in fr for k in ("SAFETY", "PROHIBITED", "BLOCKLIST", "RECITATION", "SPII")) or (
            last is not None and getattr(getattr(last, "prompt_feedback", None), "block_reason", None)):
        stop = "refusal"
    if not parts and stop == "ok":
        stop = "refusal"
    u = getattr(last, "usage_metadata", None)
    g = lambda k: (getattr(u, k, 0) or 0) if u else 0
    holder["final"] = {
        "model": model, "in_tokens": g("prompt_token_count"),
        "out_tokens": g("candidates_token_count") + g("thoughts_token_count"),
        "cached_tokens": g("cached_content_token_count"), "cost": None, "content": "".join(parts), "stop": stop}


def diagnose():
    """For the tab's 'Check the AI connection' box: which keys are found, and a tiny test call."""
    out = {"anthropic_api_key found": bool(api_key()), "gemini_api_key found": bool(gemini_key()),
           "AI used": provider_name()}
    if gemini_key():
        k = gemini_key()
        out["gemini key looks like"] = f"{k[:4]}... ({len(k)} characters)"
        try:
            import google.genai
            out["google-genai library"] = google.genai.__version__
        except Exception as e:
            out["google-genai library"] = f"NOT INSTALLED: {e}"
            return out
        holder = {}
        try:
            text = "".join(_stream_gemini([{"role": "user", "content": "Reply with the single word OK."}], "Test.",
                                          holder))
            out["test call"] = f"worked, model {holder['final']['model']}: {text.strip()[:50]!r}"
        except AdvisorError as e:
            out["test call"] = f"failed: {e}"
    return out
