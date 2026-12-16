"""
Binaytara SEO Monitor — "Claude advice" tab.

On request, sends a digest of this dashboard's numbers (for the dates, channels and sections in
the sidebar) to Claude and shows prioritized, evidence-backed suggestions. Follow-up questions
reuse the same digest. Each answer is saved to the Google Sheet (tab claude_suggestions) so the
team can look back at what was suggested and when.
"""
import time
from collections import deque

import pandas as pd
import streamlit as st

from utils import fmt_range

FOCUS = ["Whole picture", "Content to update (Google)", "UX fixes (Clarity)", "Bing", "Google AI answers",
         "Upcoming conferences"]
MAX_RUNS_PER_HOUR = 15          # protects the API bill from accidental repeat clicks
_runs = deque()
# US$ per million tokens, Claude Opus 5.5 (input, output, cache write, cache read)
PRICE = {"in": 4.0, "out": 20.0, "cache_write": 5.0, "cache_read": 0.20}


def _allowed():
    now = time.time()
    while _runs and now - _runs[0] > 3600:
        _runs.popleft()
    return len(_runs) < MAX_RUNS_PER_HOUR


def _cost(u):
    if u is None:
        return None
    g = lambda k: getattr(u, k, 0) or 0
    return (g("input_tokens") * PRICE["in"] + g("output_tokens") * PRICE["out"] +
            g("cache_creation_input_tokens") * PRICE["cache_write"] +
            g("cache_read_input_tokens") * PRICE["cache_read"]) / 1e6


def _save(dates, traffic_label, section_filter, focus, question, text):
    try:
        from data import sheets
        if not sheets.configured():
            return
        sheets.append_rows("claude_suggestions", pd.DataFrame([{
            "created_utc": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
            "range": f"{dates['curr_start']} to {dates['curr_end']}",
            "compared_with": f"{dates['prev_start']} to {dates['prev_end']}",
            "channels": traffic_label, "sections": ", ".join(section_filter), "focus": ", ".join(focus),
            "question": question[:1000], "answer": text[:45000]}]))
    except Exception:
        pass


def _ask(question, digest, dates, controls, section_filter, focus):
    from data.advisor import stream_answer
    import anthropic
    msgs = st.session_state.setdefault("adv_msgs", [])
    msgs.append({"role": "user", "content": question})
    holder = {}
    _runs.append(time.time())
    try:
        with st.chat_message("assistant"):
            text = st.write_stream(stream_answer(msgs, digest, holder))
    except anthropic.AuthenticationError:
        msgs.pop(); st.error("The Anthropic API key is not valid. Check `anthropic_api_key` in Secrets."); return
    except anthropic.PermissionDeniedError:
        msgs.pop(); st.error("The API key may not use this model, or the account has no credit left."); return
    except anthropic.RateLimitError:
        msgs.pop(); st.error("Claude is busy (rate limit). Try again in a minute."); return
    except anthropic.APIStatusError as e:
        msgs.pop(); st.error(f"Claude API error {e.status_code}: {e.message}"); return
    except anthropic.APIConnectionError:
        msgs.pop(); st.error("Could not reach the Claude API. Try again."); return
    final = holder.get("final")
    if final is None:
        msgs.pop(); return
    if final.stop_reason == "refusal":
        msgs.pop(); st.warning("Claude declined this request. Try rephrasing the question."); return
    msgs.append({"role": "assistant", "content": final.content})
    st.session_state.setdefault("adv_answers", []).append((question, text if isinstance(text, str) else str(text)))
    c = _cost(final.usage)
    st.caption(f"Model: {final.model}. Tokens: {final.usage.input_tokens:,} in "
               f"(+{getattr(final.usage, 'cache_read_input_tokens', 0) or 0:,} from cache), "
               f"{final.usage.output_tokens:,} out. Approx. cost: US${c:.2f}." if c is not None else "")
    if final.stop_reason == "max_tokens":
        st.caption("The answer hit the length limit; ask a narrower follow-up for the rest.")
    _save(dates, controls.get("traffic_label", ""), section_filter, focus, question,
          text if isinstance(text, str) else str(text))


def render(dates, traffic, section_filter, controls=None):
    from data import advisor
    controls = controls or {}
    st.caption("Ask **Claude** (Anthropic's AI) to read this dashboard's numbers for the dates, channels and "
               "sections chosen in the sidebar, and suggest what to do first. Every suggestion has to cite the "
               "numbers behind it. Only aggregated analytics are sent (page paths, search queries, counts), "
               "nothing about individual visitors.")
    if not advisor.configured():
        st.info("Claude is not connected yet. It needs an **Anthropic API key** (separate from a claude.ai "
                "subscription; billed per use, roughly US$0.10–0.30 per set of suggestions):\n\n"
                "1. Sign in at https://console.anthropic.com → **API keys** → Create key (add credit under Billing).\n"
                "2. Add it to the app's Secrets:\n```\nanthropic_api_key = \"sk-ant-...\"\n```")
        return

    key = (dates["curr_start"], dates["curr_end"], dates["prev_start"], dates["prev_end"], tuple(traffic)
           if isinstance(traffic, tuple) else traffic, tuple(section_filter))
    if st.session_state.get("adv_key") != key:          # sidebar changed: start a new conversation
        st.session_state["adv_key"] = key
        st.session_state["adv_msgs"] = []
        st.session_state["adv_answers"] = []
        st.session_state.pop("adv_digest", None)

    st.markdown(f"**Period:** {fmt_range(dates['curr_start'], dates['curr_end'])} vs "
                f"{fmt_range(dates['prev_start'], dates['prev_end'])} · **Channels:** "
                f"{controls.get('traffic_label', '')}")
    focus = st.multiselect("What should Claude focus on?", FOCUS, default=["Whole picture"], key="adv_focus")
    extra = st.text_input("Anything specific? (optional)", key="adv_extra",
                          placeholder="e.g. Why did TCN articles drop? / What should we fix on mobile first?")

    for q, a in st.session_state.get("adv_answers", []):
        with st.chat_message("user"):
            st.markdown(q)
        with st.chat_message("assistant"):
            st.markdown(a)

    first = not st.session_state.get("adv_msgs")
    label = "🧠 Get Claude's suggestions" if first else "💬 Ask this follow-up"
    if st.button(label, type="primary", key="adv_go"):
        if not _allowed():
            st.warning(f"Limit of {MAX_RUNS_PER_HOUR} requests per hour reached, to protect the API bill. "
                       "Try again later.")
            return
        if "adv_digest" not in st.session_state:
            with st.spinner("Collecting the dashboard's numbers..."):
                st.session_state["adv_digest"] = advisor.build_digest(dates, traffic, section_filter, focus)
        q = (f"Focus on: {', '.join(focus)}. " if first else "") + (extra.strip() or
             ("Give me your prioritized suggestions." if first else "Go deeper on the most important action."))
        with st.chat_message("user"):
            st.markdown(q)
        _ask(q, st.session_state["adv_digest"], dates, controls, section_filter, focus)
    if not first and st.button("Start over", key="adv_reset"):
        st.session_state["adv_msgs"] = []; st.session_state["adv_answers"] = []
        st.session_state.pop("adv_digest", None); st.rerun()

    if "adv_digest" in st.session_state:
        with st.expander("Data sent to Claude"):
            st.code(st.session_state["adv_digest"], language="markdown")
    with st.expander("Earlier suggestions (saved in the Google Sheet)"):
        try:
            from data import sheets
            h = sheets.read_tab("claude_suggestions") if sheets.configured() else pd.DataFrame()
            if h.empty:
                st.caption("None saved yet.")
            else:
                for _, r in h.tail(5).iloc[::-1].iterrows():
                    st.markdown(f"**{r.get('created_utc', '')} UTC** · {r.get('range', '')} · {r.get('focus', '')}")
                    st.markdown(str(r.get("answer", ""))[:4000])
                    st.divider()
        except Exception as e:
            st.caption(f"Could not read history: {e}")
