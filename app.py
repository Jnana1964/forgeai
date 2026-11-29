"""Streamlit UI (stretch goal): run the factory and chat with any generated agent.

    streamlit run app.py
"""
from __future__ import annotations

import json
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

st.set_page_config(page_title="ForgeAI", layout="wide")
st.title("ForgeAI: the agent that builds agents")

tab_factory, tab_chat, tab_runs = st.tabs(["Factory", "Chat with an agent", "Run artifacts"])

with tab_factory:
    st.caption("Unattended mode: clarifying questions are answered with conservative defaults and recorded as assumptions. Use the CLI with --interactive for a live intake dialogue.")
    demo = st.selectbox("Start from", ["(upload my own)"] + sorted(p.name for p in DEMOS.iterdir() if (p / "brief.txt").exists()))
    default_brief = (DEMOS / demo / "brief.txt").read_text(encoding="utf-8") if demo != "(upload my own)" else ""
    brief = st.text_area("Brief (one paragraph)", default_brief, height=140)
    uploads = st.file_uploader("Documents (pdf, docx, txt, md, csv)", accept_multiple_files=True) if demo == "(upload my own)" else None
    name = st.text_input("Run name", value=(demo if demo != "(upload my own)" else "my_agent") + time.strftime("_%m%d_%H%M"))
    tournament = st.checkbox("Prompt tournament (two candidate prompts, eval picks the winner; costs one extra dev eval)")
    if st.button("Build agent", type="primary", disabled=not brief.strip()):
        if demo == "(upload my own)":
            if not uploads:
                st.error("Upload at least one document.")
                st.stop()
            docs_dir = Path(tempfile.mkdtemp())
            for f in uploads:
                (docs_dir / f.name).write_bytes(f.getbuffer())
        else:
            docs_dir = DEMOS / demo / "docs"
        out = RUNS / name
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
        choice = st.selectbox("Agent", defs, format_func=lambda p: p.parent.name)
        if st.session_state.get("agent_path") != str(choice):
            st.session_state.agent_path = str(choice)
            st.session_state.agent = load_agent(choice, Settings())
            st.session_state.history = []
        agent = st.session_state.agent
        d = agent.defn
        st.caption(f"{d['name']}: definition v{d['lineage']['version']}, tools {', '.join(t['name'] for t in d['tools']) or 'none'}, {len(agent.docs)} documents")
        for m in st.session_state.history:
            st.chat_message(m["role"]).write(m["display"])
        q = st.chat_input("Ask the agent")
        if q:
            st.chat_message("user").write(q)
            r = agent.ask(q, [{"role": m["role"], "content": m["content"]} for m in st.session_state.history])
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
