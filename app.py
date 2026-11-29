"""Streamlit UI (stretch goal): run the factory and chat with any generated agent.

    streamlit run app.py
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path

import streamlit as st

from forgeai.chat import format_reply, load_agent
from forgeai.config import Settings
from forgeai.factory import FactoryBlocked, run_factory
from forgeai.llm import AuthError, BudgetExceeded, LLMError, QuotaExhausted

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"
DEMOS = ROOT / "demos"

# Public deployment guard (set FORGEAI_PUBLIC=1 in the host's secrets). Every visitor shares one free API quota,
# so full factory builds are capped per day and chat questions per session. Nothing here changes local use.
PUBLIC = os.getenv("FORGEAI_PUBLIC", "0") == "1"
DAILY_BUILDS = int(os.getenv("FORGEAI_DAILY_BUILDS", "2"))
CHAT_LIMIT = int(os.getenv("FORGEAI_CHAT_LIMIT", "20"))
MAX_FILES, MAX_MB = 6, 10


def _build_counter() -> Path:
    return Path(tempfile.gettempdir()) / f"forgeai_builds_{time.strftime('%Y%m%d', time.gmtime())}"


def builds_today() -> int:
    f = _build_counter()
    return int(f.read_text()) if f.exists() else 0


def safe_name(name: str) -> str:
    """Run names become folder names: keep letters, digits, dot, dash and underscore only."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", name).strip("._") or "my_agent"

st.set_page_config(page_title="ForgeAI", layout="wide")
st.markdown(
    """<style>
button[kind="primary"], button[data-testid="stBaseButton-primary"], button[data-testid="stBaseButton-primaryFormSubmit"] {background:#ffffff !important; color:#000000 !important; border:1px solid #ffffff !important;}
button[kind="primary"] p, button[data-testid="stBaseButton-primary"] p {color:#000000 !important; font-weight:600;}
button[kind="primary"]:hover {background:#d4d4d4 !important;}
</style>""",
    unsafe_allow_html=True,
)

if not st.session_state.get("entered"):
    st.markdown(
        """
<style>
#MainMenu, footer, header[data-testid="stHeader"] {display:none !important;}
[data-testid="stMainBlockContainer"], .block-container {max-width: 860px !important;}
.fs {margin: 11vh 0 1.6rem 0;}
.fs .logo {width:46px; height:46px; border-radius:11px; background:#ffffff; color:#000; font-weight:800; font-size:1.35rem;
           display:flex; align-items:center; justify-content:center; margin-bottom:1.6rem;}
.fs .type {font-family: ui-monospace, 'JetBrains Mono', Consolas, monospace; font-size: 2.1rem; color:#a3a3a3; white-space:nowrap;
           overflow:hidden; border-right: 3px solid #ffffff; width: 0; animation: typing 1.6s steps(19, end) .3s forwards, caret .5s step-end 4, caretoff .1s linear 2.1s forwards;}
.fs .type b {color:#ffffff; font-weight:800;}
.fs .sub {color:#a3a3a3; font-size:1.02rem; line-height:1.6; margin-top:1.2rem; max-width:560px; opacity:0; animation: fade .6s ease 2s forwards;}
.fs .meta {font-family: ui-monospace, Consolas, monospace; color:#737373; font-size:.78rem; margin-top:1.4rem; opacity:0; animation: fade .6s ease 2.3s forwards;}
@keyframes typing {from {width:0} to {width:19ch}}
@keyframes caret {50% {border-color: transparent}}
@keyframes caretoff {to {border-color: transparent}}
@keyframes fade {to {opacity:1}}
</style>
<div class="fs">
  <div class="logo">F</div>
  <div class="type">welcome to <b>ForgeAI</b></div>
  <div class="sub">Write one paragraph and hand over a folder of documents.<br>ForgeAI generates the agent, tests it, fixes what fails and reports what still does.</div>
  <div class="meta">2 demo runs · 16 tests passing · runs on open models</div>
  <div class="meta" style="margin-top:2.6rem; animation-delay:2.8s">click to begin</div>
</div>
""",
        unsafe_allow_html=True,
    )
    # the whole screen is one transparent button: a click anywhere opens the app
    st.markdown(
        "<style>.st-key-enter_anywhere button {position:fixed; inset:0; width:100vw; height:100vh; opacity:0; z-index:9999; cursor:pointer;}</style>",
        unsafe_allow_html=True,
    )
    if st.button("open", key="enter_anywhere"):
        st.session_state.entered = True
        st.rerun()
    st.stop()

st.markdown("<style>[data-testid=\"stMainBlockContainer\"], .block-container {max-width: 1000px !important; padding-top: 2.2rem !important; padding-left: 2rem !important; padding-right: 2rem !important;}</style>", unsafe_allow_html=True)
st.title("ForgeAI")
st.caption("Turns a one paragraph brief and a folder of documents into a tested agent, with an honest report of what still fails.")

if PUBLIC:
    st.info("Live demo on a shared free API quota. Chat with the two generated agents works right away. "
            f"A full factory build takes several minutes and is limited to {DAILY_BUILDS} per day; "
            "the finished runs are always in Run artifacts.")

tab_factory, tab_chat, tab_runs = st.tabs(["Factory", "Chat with an agent", "Run artifacts"])

with tab_factory:
    st.caption("Unattended mode: clarifying questions are answered with conservative defaults and recorded as assumptions. Use the CLI with --interactive for a live intake dialogue.")
    demo = st.selectbox("Start from", ["(upload my own)"] + sorted(p.name for p in DEMOS.iterdir() if (p / "brief.txt").exists()))
    default_brief = (DEMOS / demo / "brief.txt").read_text(encoding="utf-8") if demo != "(upload my own)" else ""
    brief = st.text_area("Brief (one paragraph)", default_brief, height=140)
    uploads = st.file_uploader("Documents (pdf, docx, txt, md, csv)", accept_multiple_files=True) if demo == "(upload my own)" else None
    name = st.text_input("Run name", value=(demo if demo != "(upload my own)" else "my_agent") + time.strftime("_%m%d_%H%M"))
    tournament = st.checkbox("Prompt tournament (two candidate prompts, eval picks the winner; costs one extra dev eval)")
    capped = PUBLIC and builds_today() >= DAILY_BUILDS
    if capped:
        st.warning("Today's live builds are used up. Chat with the generated agents, read the finished runs in Run artifacts, or run it locally (see the README).")
    if st.button("Build agent", type="primary", disabled=capped or not brief.strip()):
        if demo == "(upload my own)":
            if not uploads:
                st.error("Upload at least one document.")
                st.stop()
            if PUBLIC and (len(uploads) > MAX_FILES or sum(f.size for f in uploads) > MAX_MB * 1024 * 1024):
                st.error(f"The live demo accepts up to {MAX_FILES} files and {MAX_MB} MB in total.")
                st.stop()
            docs_dir = Path(tempfile.mkdtemp())
            for f in uploads:
                (docs_dir / Path(f.name).name).write_bytes(f.getbuffer())
        else:
            docs_dir = DEMOS / demo / "docs"
        if PUBLIC:
            _build_counter().write_text(str(builds_today() + 1))
        out = RUNS / safe_name(name)
        lines: list[str] = []
        box = st.status("Running the factory...", expanded=True)
        holder = box.empty()

        def log(msg: str):
            lines.append(msg)
            holder.code("\n".join(lines[-40:]))

        try:
            summary = run_factory(brief, docs_dir, out, Settings(), tournament=tournament, log=log)
            box.update(label=f"Done: {summary['final_score']['passed']}/{summary['final_score']['total']} cases pass", state="complete")
            st.markdown((out / "REPORT.md").read_text(encoding="utf-8"))
        except (FactoryBlocked, LLMError, BudgetExceeded, QuotaExhausted, AuthError) as e:
            box.update(label="Stopped", state="error")
            st.error(str(e))

with tab_chat:
    defs = sorted(RUNS.glob("*/agent_definition.json")) if RUNS.exists() else []
    if not defs:
        st.info("No generated agents yet. Build one in the Factory tab or with the CLI.")
    else:
        c1, c2 = st.columns(2)
        choice = c1.selectbox("Agent", defs, format_func=lambda p: p.parent.name)
        model = c2.selectbox(
            "Run on model",
            ["(model in the definition)", "groq:openai/gpt-oss-20b", "groq:openai/gpt-oss-120b", "groq:qwen/qwen3.8-27b"],
            help="Any generated definition runs on any model; switch if one model's daily quota is used up.",
        )
        override = None if model.startswith("(") else model
        key = f"{choice}|{override}"
        if st.session_state.get("agent_key") != key:
            st.session_state.agent_key = key
            st.session_state.agent = load_agent(choice, Settings(), override)
            st.session_state.history = []
        agent = st.session_state.agent
        d = agent.defn
        st.caption(f"{d['name']} on {agent.llm.name}: definition v{d['lineage']['version']}, tools {', '.join(t['name'] for t in d['tools']) or 'none'}, {len(agent.docs)} documents")
        for m in st.session_state.history:
            st.chat_message(m["role"]).write(m["display"])
        asked = len(st.session_state.history) // 2
        if PUBLIC and asked >= CHAT_LIMIT:
            st.info(f"This session has asked {CHAT_LIMIT} questions, the live demo limit. Refresh the page to start a new one.")
        q = st.chat_input("Ask the agent", disabled=PUBLIC and asked >= CHAT_LIMIT)
        if q:
            st.chat_message("user").write(q)
            try:
                r = agent.ask(q, [{"role": m["role"], "content": m["content"]} for m in st.session_state.history])
            except Exception as e:
                st.error(f"Model call failed: {e}. Try another model in the picker above.")
                st.stop()
            shown = format_reply(r)
            st.chat_message("assistant").write(shown)
            st.session_state.history += [{"role": "user", "content": q, "display": q}, {"role": "assistant", "content": r["answer"], "display": shown}]

with tab_runs:
    runs = sorted(p for p in RUNS.iterdir() if (p / "REPORT.md").exists()) if RUNS.exists() else []
    if runs:
        run = st.selectbox("Run", runs, format_func=lambda p: p.name)
        st.markdown((run / "REPORT.md").read_text(encoding="utf-8"))
        with st.expander("Eval set"):
            st.json(json.loads((run / "06_evalset.json").read_text(encoding="utf-8")))
        with st.expander("Iteration log"):
            st.json(json.loads((run / "07_iteration_log.json").read_text(encoding="utf-8")))
    else:
        st.info("No completed runs yet.")
