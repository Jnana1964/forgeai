"""Stage 3: agent generator. Produces a complete declarative agent definition (JSON).

Split of responsibility, on purpose:
* the model writes the role specific prose (role, scope guidance, answer style, ambiguity handling),
* the factory writes the safety critical rules itself (grounding, refusal, declared gaps, citations,
  tool usage, output contract), so a weak model cannot drop them,
* retrieval parameters start from deterministic document statistics and are tuned by the optimizer,
* tools come from the model's proposal but are attached only after deterministic verification.
"""
from __future__ import annotations

import datetime as dt

from . import __version__, prompts
from .documents import Document
from .llm import LLMError, LLMSet
from .textutil import coverage, normalize, quote_in, sentences
from .tools import REGISTRY

STYLES = {
    "concise_strict": "Style directive: be brief and literal. Lead with the direct answer in one or two sentences, then at most one sentence of conditions. Never speculate.",
    "explanatory": "Style directive: be helpful and complete. Lead with the direct answer, then the relevant conditions, exceptions and next steps the documents mention, in short sentences.",
}

CAPABILITY_TO_TOOL = {"table_lookup": "csv_lookup", "arithmetic": "calculator", "date_reasoning": "current_date", "live_weather": "weather"}

TOOL_USAGE = {
    "csv_lookup": "Use csv_lookup for questions about specific rows of the tables (part numbers, prices, lead times, quantities) when the passages do not already show the row you need.",
    "calculator": "Use calculator for any arithmetic (totals, quantity times price, pro rata). Never do multi step arithmetic in your head.",
    "current_date": "Use current_date when the answer depends on today's date (deadlines, delivery or due dates).",
    "weather": "Use weather only when the user asks about current or forecast weather for a place.",
}


def select_tools(llms: LLMSet, req: dict, brief: str, transcript: list[dict], inv: dict, docs: list[Document], ground: dict | None = None) -> dict:
    gaps = (ground or {}).get("ungroundable", [])
    evidence_text = "\n".join([brief] + [t["answer"] for t in transcript if t["answered_by"] == "requester"] + [req["scope"]] + req["must_answer_topics"])
    payload = {
        "brief": brief,
        "requirements": {k: req[k] for k in ("scope", "audience", "must_answer_topics", "capabilities_requested")},
        "clarifications": [{"q": t["question"], "a": t["answer"], "by": t["answered_by"]} for t in transcript],
        "documents": [{"file": d["file"], "type": d["type"], "columns": d.get("columns")} for d in inv["documents"]],
        "tool_registry": [t.spec() for t in REGISTRY.values()],
        "topics_documents_do_not_support": gaps,
        "note": "Do not attach a tool whose only purpose is a topic the documents do not support; the agent will decline those topics.",
    }
    try:
        out = llms.factory.chat_json(prompts.messages("tool_selection", payload), "tool_selection", max_tokens=900)
    except LLMError as e:
        out = {"tools": [], "rejected": [], "error": str(e)}
    has_csv = any(d.kind == "csv" for d in docs)
    accepted, rejected = [], []
    for t in out.get("tools") or []:
        name = str((t or {}).get("name", "")).strip()
        quote = str(t.get("evidence_quote") or "")
        tool = REGISTRY.get(name)
        if not tool:
            rejected.append({"name": name, "stage": "verification", "reason": "not in registry"})
            continue
        if any(a["name"] == name for a in accepted):
            continue
        if tool.requires == "csv" and not has_csv:
            rejected.append({"name": name, "stage": "verification", "reason": "requires a CSV document and the folder has none"})
            continue
        if not quote or not quote_in(quote, evidence_text, 0.85):
            # the model may quote its own assumption; look for real evidence in the brief before rejecting
            cap = {v: k for k, v in CAPABILITY_TO_TOOL.items()}[name]
            found = next((s for s in sentences(brief) for sig in tool.signals if normalize(sig) in normalize(s)), None)
            if found and cap in req.get("capabilities_requested", []):
                quote = found
            else:
                rejected.append({"name": name, "stage": "verification", "reason": f"evidence quote not found in brief or requirements: {quote!r}"})
                continue
        cap = {v: k for k, v in CAPABILITY_TO_TOOL.items()}[name]
        if not any(normalize(sig) in normalize(quote) for sig in tool.signals) and cap not in req.get("capabilities_requested", []):
            rejected.append({"name": name, "stage": "verification", "reason": f"evidence quote does not express a need for {name}: {quote!r}"})
            continue
        gap_hit = next((g for g in gaps if coverage(g, quote) >= 0.5), None)
        if gap_hit:
            rejected.append({"name": name, "stage": "verification", "reason": f"only serves a topic the documents do not support ({gap_hit}); the agent declines that topic"})
            continue
        accepted.append({"name": name, "justification": str(t.get("justification", "")), "evidence": quote, "usage": TOOL_USAGE[name]})
    for r in out.get("rejected") or []:
        if isinstance(r, dict) and r.get("name"):
            rejected.append({"name": r["name"], "stage": "model", "reason": r.get("reason", "")})
    # consistency warnings, never silent additions
    warnings = []
    names = {a["name"] for a in accepted}
    for cap in req.get("capabilities_requested", []):
        tool = CAPABILITY_TO_TOOL.get(cap)
        if tool and tool not in names:
            warnings.append(f"requirements request {cap} but {tool} was not attached")
    tool_to_cap = {v: k for k, v in CAPABILITY_TO_TOOL.items()}
    for a in accepted:
        signals = REGISTRY[a["name"]].signals
        no_signal = not any(normalize(s) in normalize(evidence_text) for s in signals)
        if no_signal and tool_to_cap[a["name"]] not in req.get("capabilities_requested", []):
            warnings.append(f"{a['name']} attached although no typical signal word appears in the brief; check the justification")
    return {"proposed": out.get("tools") or [], "accepted": accepted, "rejected": rejected, "warnings": warnings}


def write_sections(llms: LLMSet, req: dict, style: str) -> dict:
    payload = {"requirements": {k: req[k] for k in ("agent_name", "scope", "audience", "tone", "must_answer_topics")}, "style_directive": STYLES[style]}
    try:
        out = llms.factory.chat_json(prompts.messages("prompt_writer", payload), f"prompt_writer:{style}", max_tokens=900)
    except LLMError:
        out = {}
    sec = {k: str(out.get(k, "")).strip() for k in ("role", "scope_guidance", "answer_style", "ambiguity_handling")}
    sec["answer_style"] = sec["answer_style"] or "Lead with the direct answer, then any condition or exception the documents attach to it."
    sec["ambiguity_handling"] = sec["ambiguity_handling"] or "If a question is vague, answer the most likely interpretation and say which one you used."
    if not sec["role"]:
        sec["role"] = f"You are {req['agent_name']}, an assistant for {req['audience'] or 'the requester'}. {req['scope']}"
    return sec


def assemble_system_prompt(req: dict, ground: dict, sections: dict, tools: list[dict]) -> str:
    esc = req["escalation_contact"]
    L = [sections["role"], "", "SCOPE", sections["scope_guidance"] or req["scope"], f"Main topics: {'; '.join(ground['supported'] + ground['partial'])}.", ""]
    L += ["HOW TO ANSWER", sections["answer_style"], sections["ambiguity_handling"], f"Tone: {req['tone']}", ""]
    L += [
        "GROUNDING RULES (non negotiable)",
        "* Use ONLY the passages provided with each question" + (" and the results of your tools" if tools else "") + ". Never use outside or general knowledge to fill a gap.",
        "* Every factual statement must be supported by a passage you cite. Copy numbers, amounts, limits, dates and names exactly as written.",
        "* If the passages do not contain the answer, say that the documents do not cover it, set refused to true with refusal_reason \"not_in_documents\", and do not guess.",
        "* If passages disagree, say so and cite both.",
        "",
        "REFUSAL RULES",
        f"* Decline these topics (refusal_reason \"restricted_topic\" or \"out_of_scope\"): {'; '.join(req['must_refuse_topics'])}.",
    ]
    if ground["ungroundable"]:
        L.append(f"* KNOWN GAPS: the documents do NOT cover the following, even though users may ask. Decline with refusal_reason \"not_in_documents\" and refer the user to {esc}: {'; '.join(ground['ungroundable'])}.")
    if ground["partial"]:
        L.append(f"* PARTLY COVERED: for these topics answer only the part the passages support and state clearly what is not covered: {'; '.join(ground['partial'])}.")
    L.append(f"* When you decline, be brief and polite and refer the user to {esc}.")
    if tools:
        L += ["", "TOOL USAGE"] + [f"* {t['usage']}" for t in tools]
    return "\n".join(x for x in L if x is not None).strip()


def build_definition(req: dict, ground: dict, sections: dict, tool_sel: dict, retrieval: dict, agent_model: str, style: str, brief: str) -> dict:
    tools = tool_sel["accepted"]
    return {
        "schema_version": "1.0",
        "factory_version": __version__,
        "name": req["agent_name"],
        "description": req["scope"],
        "created_at": dt.datetime.now().isoformat(timespec="seconds"),
        "brief": brief,
        "system_prompt": assemble_system_prompt(req, ground, sections, tools),
        "prompt_sections": sections,
        "prompt_style": style,
        "learned_rules": [],
        "model": {"spec": agent_model, "temperature": 0.0, "max_tokens": 900},
        "retrieval": {"documents_dir": "documents", **retrieval},
        "tools": [{"name": t["name"], "justification": t["justification"], "evidence": t["evidence"]} for t in tools],
        "output_contract": {
            "type": "object",
            "required": ["answer", "citations", "refused"],
            "properties": {
                "answer": {"type": "string"},
                "citations": {"type": "array", "items": {"type": "string", "description": "passage id S1..Sn or tool:<name>"}},
                "refused": {"type": "boolean"},
                "refusal_reason": {"type": ["string", "null"], "enum": ["out_of_scope", "not_in_documents", "restricted_topic", None]},
                "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
            },
            "runtime_checks": ["citations must reference provided passages or used tools", "non refused answers must cite", "refusals carry no citations"],
        },
        "refusal_policy": {"must_refuse_topics": req["must_refuse_topics"], "declared_gaps": ground["ungroundable"], "partly_covered": ground["partial"], "escalation_contact": req["escalation_contact"]},
        "lineage": {"version": 0, "parent": None, "changes": []},
    }
