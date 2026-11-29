"""Stage 1: intake interviewer. At most 5 questions, then a structured requirements document."""
from __future__ import annotations

from typing import Callable

from . import prompts
from .llm import LLMSet

MAX_QUESTIONS = 5


def interview(llms: LLMSet, brief: str, inv: dict, ask: Callable[[dict], str] | None) -> list[dict]:
    """ask(question) returns the human answer; empty string or None means accept the default.
    With ask=None the run is unattended and every default is recorded as an assumption."""
    out = llms.factory.chat_json(prompts.messages("intake_questions", {"brief": brief, "document_inventory": inv}), "intake_questions", max_tokens=1200)
    qs = [q for q in (out.get("questions") or []) if isinstance(q, dict) and q.get("question")][:MAX_QUESTIONS]
    transcript = []
    for i, q in enumerate(qs, 1):
        default = str(q.get("default_answer") or "Use the safest reasonable assumption given the documents.")
        answer, by = None, "assumed_default"
        if ask is not None:
            got = ask({"n": i, "total": len(qs), "question": q["question"], "why": q.get("why_it_matters", ""), "default": default})
            if got and got.strip():
                answer, by = got.strip(), "requester"
        transcript.append({"id": f"q{i}", "question": q["question"], "why_it_matters": q.get("why_it_matters", ""), "answer": answer or default, "answered_by": by})
    return transcript


def _clean_list(x, limit: int) -> list[str]:
    if not isinstance(x, list):
        return []
    seen, out = set(), []
    for v in x:
        s = str(v).strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out[:limit]


def write_requirements(llms: LLMSet, brief: str, inv: dict, transcript: list[dict]) -> dict:
    qa = [{"question": t["question"], "answer": t["answer"], "status": "confirmed" if t["answered_by"] == "requester" else "assumed"} for t in transcript]
    req = llms.factory.chat_json(prompts.messages("requirements", {"brief": brief, "document_inventory": inv, "clarifications": qa}), "requirements", max_tokens=1800)
    clean = {
        "agent_name": str(req.get("agent_name") or "Document Assistant").strip()[:60],
        "scope": str(req.get("scope", "")).strip(),
        "audience": str(req.get("audience", "")).strip(),
        "tone": str(req.get("tone", "")).strip() or "Professional, clear and concise.",
        "must_answer_topics": _clean_list(req.get("must_answer_topics"), 8),
        "must_refuse_topics": _clean_list(req.get("must_refuse_topics"), 6),
        "capabilities_requested": [c for c in _clean_list(req.get("capabilities_requested"), 4) if c in {"table_lookup", "arithmetic", "date_reasoning", "live_weather"}],
        "escalation_contact": str(req.get("escalation_contact") or "the responsible team").strip(),
        "assumptions": _clean_list(req.get("assumptions"), 12),
    }
    if not clean["must_answer_topics"]:
        raise RuntimeError("Requirements writer produced no must answer topics; cannot continue.")
    if not any("general knowledge" in t.lower() or "unrelated" in t.lower() for t in clean["must_refuse_topics"]):
        clean["must_refuse_topics"].append("unrelated general knowledge questions")
    return clean


def requirements_markdown(req: dict, transcript: list[dict], ground: dict | None) -> str:
    L = [f"# Requirements: {req['agent_name']}", "", f"**Scope:** {req['scope']}", "", f"**Audience:** {req['audience']}", "", f"**Tone:** {req['tone']}", ""]
    L += ["## Must answer topics", ""]
    verdicts = {t["topic"]: t for t in (ground or {}).get("topics", [])}
    for t in req["must_answer_topics"]:
        v = verdicts.get(t)
        tag = f" (groundability: **{v['final']}**)" if v else ""
        L.append(f"* {t}{tag}")
    L += ["", "## Must refuse topics", ""] + [f"* {t}" for t in req["must_refuse_topics"]]
    if ground:
        L += ["", "## Groundability flags", ""]
        if ground["ungroundable"]:
            L += [f"* NOT SUPPORTED by the documents: **{t}**. The agent will decline this and refer users to {req['escalation_contact']}." for t in ground["ungroundable"]]
        if ground["partial"]:
            L += [f"* Only partly supported: **{t}**. The agent answers the covered part and says what is missing." for t in ground["partial"]]
        if not ground["ungroundable"] and not ground["partial"]:
            L.append("* All must answer topics are supported by the documents.")
    L += ["", "## Capabilities requested", ""] + ([f"* {c}" for c in req["capabilities_requested"]] or ["* none beyond answering from documents"])
    L += ["", f"**Escalation contact:** {req['escalation_contact']}", "", "## Clarifying questions", ""]
    for t in transcript:
        L.append(f"* **{t['question']}** {t['answer']} _({t['answered_by'].replace('_', ' ')})_")
    L += ["", "## Assumptions", ""] + [f"* {a}" for a in req["assumptions"]]
    return "\n".join(L) + "\n"
