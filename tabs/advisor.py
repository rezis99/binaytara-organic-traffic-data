"""
Binaytara SEO Monitor — "AI advice" tab.

On request, sends a digest of this dashboard's numbers (for the dates, channels and sections in
the sidebar) to Google Gemini or Claude (whichever has a key in Secrets) and shows prioritized, evidence-backed suggestions. Follow-up questions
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
SUGGESTIONS_TAB = "claude_suggestions"   # name kept so earlier answers stay in one place


def _allowed():
    now = time.time()
    while _runs and now - _runs[0] > 3600:
        _runs.popleft()
    return len(_runs) < MAX_RUNS_PER_HOUR


def _save(dates, traffic_label, section_filter, focus, question, text, model=""):
    try:
        from data import sheets
        if not sheets.configured():
            return
        sheets.append_rows(SUGGESTIONS_TAB, pd.DataFrame([{
            "created_utc": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
            "range": f"{dates['curr_start']} to {dates['curr_end']}",
            "compared_with": f"{dates['prev_start']} to {dates['prev_end']}",
            "channels": traffic_label, "sections": ", ".join(section_filter), "focus": ", ".join(focus),
            "question": question[:1000], "answer": text[:45000], "model": model}]))
    except Exception:
        pass


def _ask(question, digest, dates, controls, section_filter, focus):
    from data.advisor import stream_answer, AdvisorError, provider_name
    name = provider_name()
    msgs = st.session_state.setdefault("adv_msgs", [])
    msgs.append({"role": "user", "content": question})
    holder = {}
    _runs.append(time.time())
    try:
        with st.chat_message("assistant"):
            text = st.write_stream(stream_answer(msgs, digest, holder))
    except AdvisorError as e:
        msgs.pop(); st.error(str(e)); return
    final = holder.get("final")
    if final is None:
        msgs.pop(); return
    if final["stop"] == "refusal":
        msgs.pop(); st.warning(f"{name} declined or returned nothing for this request. Try rephrasing the question."); return
    text = text if isinstance(text, str) else "".join(str(x) for x in text)
    msgs.append({"role": "assistant", "content": final["content"]})
    st.session_state.setdefault("adv_answers", []).append((question, text))
    cost = (f" Approx. cost: US${final['cost']:.2f}." if final["cost"] is not None
            else " Free tier: no cost.")
    st.caption(f"Model: {final['model']}. Tokens: {final['in_tokens']:,} in "
               f"(+{final['cached_tokens']:,} from cache), {final['out_tokens']:,} out.{cost}")
    if final["stop"] == "max_tokens":
        st.caption("The answer hit the length limit; ask a narrower follow-up for the rest.")
    _save(dates, controls.get("traffic_label", ""), section_filter, focus, question, text, final["model"])


def render(dates, traffic, section_filter, controls=None):
    from data import advisor
    controls = controls or {}
    name = advisor.provider_name()
    st.caption(f"Ask **{name}** to read this dashboard's numbers for the dates, channels and "
               "sections chosen in the sidebar, and suggest what to do first. Every suggestion has to cite the "
               "numbers behind it. Only aggregated analytics are sent (page paths, search queries, counts), "
               "nothing about individual visitors.")
    with st.expander("🔧 Check the AI connection"):
        st.caption("Shows which keys the app can see and sends a one-word test to the AI "
                   "(uses 1 free request).")
        if st.button("Run check", key="adv_diag"):
            with st.spinner("Checking..."):
                for k, v in advisor.diagnose().items():
                    st.markdown(f"- **{k}:** {v}")
    if not advisor.configured():
        st.info("No AI is connected yet. Add **one** of these keys to the app's Secrets:\n\n"
                "**Google Gemini (free tier):** sign in at https://aistudio.google.com → **Get API key** → "
                "Create API key. Then:\n```\ngemini_api_key = \"...\"\n```\n"
                "On the free tier Google may use what is sent to improve its products; only aggregated "
                "analytics are sent.\n\n"
                "**Claude (paid, per use, a few cents per run):** https://console.anthropic.com → API keys. Then:"
                "\n```\nanthropic_api_key = \"sk-ant-...\"\n```\nIf both are set, Claude is used.")
        return
    if advisor.provider() == "gemini":
        st.caption("Using Google Gemini's free tier: Google may use what is sent to improve its products. "
                   "Free-tier limits allow a limited number of requests per minute and per day.")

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
    focus = st.multiselect(f"What should {name} focus on?", FOCUS, default=["Whole picture"], key="adv_focus")
    extra = st.text_input("Anything specific? (optional)", key="adv_extra",
                          placeholder="e.g. Why did TCN articles drop? / What should we fix on mobile first?")

    for q, a in st.session_state.get("adv_answers", []):
        with st.chat_message("user"):
            st.markdown(q)
        with st.chat_message("assistant"):
            st.markdown(a)

    first = not st.session_state.get("adv_msgs")
    label = f"🧠 Get {name}'s suggestions" if first else "💬 Ask this follow-up"
    if st.button(label, type="primary", key="adv_go"):
        if not _allowed():
            st.warning(f"Limit of {MAX_RUNS_PER_HOUR} requests per hour reached, to protect the API quota. "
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
        with st.expander(f"Data sent to {name}"):
            st.code(st.session_state["adv_digest"], language="markdown")
    with st.expander("Earlier suggestions (saved in the Google Sheet)"):
        try:
            from data import sheets
            h = sheets.read_tab(SUGGESTIONS_TAB) if sheets.configured() else pd.DataFrame()
            if h.empty:
                st.caption("None saved yet.")
            else:
                for _, r in h.tail(5).iloc[::-1].iterrows():
                    st.markdown(f"**{r.get('created_utc', '')} UTC** · {r.get('range', '')} · {r.get('focus', '')}"
                                + (f" · {r.get('model')}" if r.get("model") else ""))
                    st.markdown(str(r.get("answer", ""))[:4000])
                    st.divider()
        except Exception as e:
            st.caption(f"Could not read history: {e}")
