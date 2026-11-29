"""Generic chat runner: loads ANY agent definition produced by ForgeAI and chats with it in the terminal."""
from __future__ import annotations

import json
from pathlib import Path

from .agent_runtime import Agent
from .config import Settings
from .llm import LLMSet


def load_agent(definition_path: str | Path, settings: Settings, model_override: str | None = None) -> Agent:
    """Runs the agent on the model in its definition, unless model_override is given (e.g. that model's quota is used up)."""
    path = Path(definition_path)
    if path.is_dir():
        path = path / "agent_definition.json"
    defn = json.loads(path.read_text(encoding="utf-8"))
    spec = defn.get("model", {}).get("spec")
    if model_override:
        settings = settings.with_overrides(agent_model=model_override)
    elif spec and not settings.agent_model.startswith("mock:"):
        settings = settings.with_overrides(agent_model=spec)
    llms = LLMSet(settings)
    return Agent(defn, path.parent, llms.agent)


def format_reply(r: dict) -> str:
    lines = [r["answer"] or "(empty answer)"]
    if r["refused"]:
        lines.append(f"  [declined: {r.get('refusal_reason') or 'refused'}]")
    srcs = []
    for c in r["citations"]:
        if c.startswith("tool:"):
            srcs.append(c)
        else:
            p = next((x for x in r["retrieved"] if x["id"] == c), None)
            if p:
                srcs.append(f"{p['source']} p.{p['page']}")
    if srcs:
        lines.append("  sources: " + "; ".join(dict.fromkeys(srcs)))
    for t in r["tool_trace"]:
        lines.append(f"  tool {t['tool']}({json.dumps(t.get('args'))}) -> {json.dumps(t.get('result'))[:200]}")
    if r["contract_errors"]:
        lines.append("  contract warnings: " + ", ".join(r["contract_errors"]))
    return "\n".join(lines)


def repl(definition_path: str, settings: Settings, question: str | None = None, model_override: str | None = None) -> None:
    agent = load_agent(definition_path, settings, model_override)
    d = agent.defn
    if question:
        print(format_reply(agent.ask(question)))
        return
    print(f"\n{d['name']}  (model {agent.llm.name}, definition v{d['lineage']['version']}, tools: {', '.join(t['name'] for t in d['tools']) or 'none'}, {len(agent.docs)} documents)")
    print("Type your question. Commands: :sources, :reset, :quit\n")
    history: list[dict] = []
    while True:
        try:
            q = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not q:
            continue
        if q in (":quit", ":q", "exit"):
            break
        if q == ":reset":
            history = []
            print("(conversation cleared)")
            continue
        if q == ":sources":
            for doc in agent.docs:
                print(f"  {doc.doc_id} ({doc.kind})")
            continue
        try:
            r = agent.ask(q, history)
        except Exception as e:  # never drop the user out of the chat on a provider error
            print(f"agent> (error: {e})\n")
            continue
        print("agent> " + format_reply(r) + "\n")
        history += [{"role": "user", "content": q}, {"role": "assistant", "content": r["answer"]}]
