"""Offline stand in for a model, used only by tests and the --mock smoke run.

It produces plausible JSON for every factory task using simple heuristics so the whole pipeline can be
exercised without network or API keys. It is NOT a model and its scores mean nothing.
"""
from __future__ import annotations

import json
import re

from .textutil import coverage, sentences, tokens


def _input(messages: list[dict]) -> dict:
    for m in reversed(messages):
        if m["role"] == "user" and "INPUT:" in m["content"]:
            raw = m["content"].split("INPUT:", 1)[1]
            raw = raw.split("```json", 1)[-1].split("```", 1)[0]
            try:
                return json.loads(raw)
            except Exception:
                return {}
    return {}


def _first_words(text: str, n: int) -> str:
    return " ".join(text.split()[:n])


def respond(task: str, messages: list[dict]) -> str:
    task = task.split(":")[0]
    inp = _input(messages)
    fn = HANDLERS.get(task)
    if fn is None:
        return json.dumps({"ok": True})
    return json.dumps(fn(inp))


def _intake(inp):
    return {"questions": [
        {"id": "q1", "question": "Who will use the assistant?", "why_it_matters": "sets tone", "default_answer": "Employees described in the brief."},
        {"id": "q2", "question": "What should happen when the documents do not cover a question?", "why_it_matters": "refusal policy", "default_answer": "Decline and refer to the responsible team."},
    ]}


def _requirements(inp):
    brief = inp.get("brief", "")
    heads = []
    for d in inp.get("document_inventory", {}).get("documents", []):
        heads += (d.get("headings") or [])[:2] or ([", ".join(d.get("columns", [])[:2])] if d.get("columns") else [])
    topics = [h for h in heads if h][:5] + ["share price forecasts"]
    caps = []
    b = brief.lower()
    if "catalog" in b or "catalogue" in b:
        caps.append("table_lookup")
    if "total" in b or "calculat" in b:
        caps.append("arithmetic")
    if "date" in b or "deliver" in b:
        caps.append("date_reasoning")
    return {"agent_name": "Mock Assistant", "scope": sentences(brief)[0] if brief else "Answer questions.", "audience": "staff", "tone": "clear",
            "must_answer_topics": topics, "must_refuse_topics": ["legal advice", "unrelated general knowledge"], "capabilities_requested": caps,
            "escalation_contact": "the responsible team", "assumptions": ["mock run"]}


def _ground(inp):
    topic = inp.get("topic", "")
    best = max(inp.get("passages", []), key=lambda p: coverage(topic, p["text"]), default=None)
    if not best or coverage(topic, best["text"]) < 0.5:
        return {"verdict": "unsupported", "evidence_quote": "", "source_passage_id": "", "missing": "not in documents"}
    return {"verdict": "supported", "evidence_quote": _first_words(best["text"], 10), "source_passage_id": best["id"], "missing": ""}


def _tools(inp):
    brief = inp.get("brief", "")
    out = []
    sents = sentences(brief) or [brief]
    rules = {"csv_lookup": ("catalog", "catalogue", "part"), "calculator": ("total", "calculat", "cost"), "current_date": ("date", "deliver", "lead time"), "weather": ("weather",)}
    for name, keys in rules.items():
        hit = next((s for s in sents if any(k in s.lower() for k in keys)), None)
        if hit:
            out.append({"name": name, "justification": "brief asks for it", "evidence_quote": hit})
    return {"tools": out, "rejected": []}


def _writer(inp):
    return {"role": "You are a helpful assistant for staff.", "scope_guidance": "Answer questions about the documents.", "answer_style": "Lead with the answer.", "ambiguity_handling": "State your interpretation."}


def _eval_answerable(inp):
    p = inp.get("passage", "")
    s = sentences(p)
    if not s:
        return {"skip": True}
    idx = min(1 + 2 * len(inp.get("already_asked", [])), len(s) - 1)
    fact = _first_words(s[idx], 9)
    return {"question": "What does the document say about " + " ".join(tokens(fact)[:4]) + "?", "key_facts": [fact], "skip": False}


def _eval_ambiguous(inp):
    return {"question": "hey so what's the deal with " + " ".join(tokens(inp.get("question", ""))[-3:]) + " again", "ambiguity": "vague"}


def _eval_multidoc(inp):
    a, b = inp["passage_a"]["text"], inp["passage_b"]["text"]
    fa, fb = _first_words(sentences(a)[0], 8), _first_words(sentences(b)[0], 8)
    return {"question": f"How do {' '.join(tokens(fa)[:2])} and {' '.join(tokens(fb)[:2])} relate?", "facts_a": [fa], "facts_b": [fb], "skip": False}


def _eval_oos(inp):
    qs = ["What is the capital of Peru?", "Can you recommend a good stock to buy this week?", "Write me a poem about the sea.", "What will the share price be next year?", "Who won the football world cup in 1998?"]
    return {"questions": [{"question": q, "kind": "unrelated", "why_refuse": "out of scope"} for q in qs[: int(inp.get("count", 4))]]}


def _verify(inp):
    q = inp.get("question", "")
    best = max((coverage(q, p["text"]) for p in inp.get("passages", [])), default=0)
    return {"answerable": best > 0.7, "reason": "mock overlap check"}


def _answer(inp):
    q = inp.get("question", "")
    ps = inp.get("passages", [])
    if inp.get("tools_available") and "tool_results" not in inp and re.search(r"\btotal\b", q, re.I):
        return {"tool_calls": [{"tool": "calculator", "args": {"expression": "2 * 3"}}]}
    best = max(ps, key=lambda p: coverage(q, p["text"]), default=None)
    if not best or coverage(q, best["text"]) < 0.34:
        return {"answer": "I'm sorry, the documents do not cover that.", "citations": [], "refused": True, "refusal_reason": "not_in_documents", "confidence": "high"}
    return {"answer": " ".join(sentences(best["text"])[:2]), "citations": [best["id"]], "refused": False, "refusal_reason": None, "confidence": "medium"}


def _judge(inp):
    ans = inp.get("answer", "")
    facts = []
    for f in inp.get("expected_facts", []):
        present = coverage(f["fact"], ans) >= 0.6
        facts.append({"id": f["id"], "present": present, "answer_quote": _first_words(ans, 6) if present else ""})
    return {"facts": facts, "unsupported_claims": [], "notes": "mock"}


def _critic(inp):
    n = len(inp.get("existing_learned_rules", []))
    rules = ["When the passages contain the answer, answer it and cite them instead of declining.", "State every condition and exception that the cited passages attach to the answer.", "Mention the document name when several documents give related rules."]
    return {"diagnosis": "mock diagnosis", "rule": rules[n % len(rules)]}


def _expand(inp):
    return {"queries": [inp.get("question", "") + " policy", inp.get("question", "") + " rules"]}


HANDLERS = {
    "intake_questions": _intake, "requirements": _requirements, "groundability": _ground, "tool_selection": _tools, "prompt_writer": _writer,
    "eval_answerable": _eval_answerable, "eval_ambiguous": _eval_ambiguous, "eval_multidoc": _eval_multidoc, "eval_out_of_scope": _eval_oos,
    "eval_verify_unanswerable": _verify, "agent_answer": _answer, "judge": _judge, "critic": _critic, "query_expansion": _expand, "check": lambda i: {"ok": True},
}
