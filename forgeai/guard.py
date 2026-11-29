"""Stage 2: groundability guard.

Every must answer topic is checked against the documents BEFORE an agent exists. The model's verdict
is not trusted on its own: a "supported" verdict needs an evidence quote that string matching finds in
the retrieved passages, and a topic with zero keyword overlap is unsupported without asking a model.
Unsupported topics become declared gaps: the agent is told to decline them and the eval set tests that it does.
"""
from __future__ import annotations

from . import prompts
from .llm import LLMError, LLMSet
from .retrieval import BM25Index
from .textutil import coverage, quote_in


def check(llms: LLMSet, req: dict, index: BM25Index) -> dict:
    topics = []
    for topic in req["must_answer_topics"]:
        hits = index.search(topic + " " + req.get("scope", "")[:120], 4)
        hits_topic = index.search(topic, 4)
        seen, merged = set(), []
        for c, s in hits_topic + hits:
            if c.chunk_id not in seen:
                seen.add(c.chunk_id)
                merged.append((c, s))
        merged = merged[:4]
        rec = {"topic": topic, "retrieved": [c.chunk_id for c, _ in merged]}
        best_cov = max((coverage(topic, c.text) for c, _ in merged), default=0.0)
        rec["keyword_coverage"] = round(best_cov, 2)
        if not merged or best_cov == 0.0:
            rec.update({"model_verdict": None, "evidence_quote": "", "evidence_verified": False, "final": "unsupported", "reason": "no passage shares any keyword with the topic"})
            topics.append(rec)
            continue
        passages = [{"id": f"P{i + 1}", "source": c.doc_id, "text": c.text} for i, (c, _) in enumerate(merged)]
        try:
            out = llms.factory.chat_json(prompts.messages("groundability", {"topic": topic, "passages": passages}), "groundability", max_tokens=600)
        except LLMError as e:
            rec.update({"model_verdict": None, "evidence_quote": "", "evidence_verified": False, "final": "partial", "reason": f"checker failed ({e}); treated as partly supported"})
            topics.append(rec)
            continue
        verdict = str(out.get("verdict", "unsupported")).lower().strip()
        quote = str(out.get("evidence_quote") or "")
        verified = bool(quote) and any(quote_in(quote, p["text"]) for p in passages)
        if verdict in ("supported", "partial") and not verified:
            final, reason = "partial", "model claimed support but its evidence quote was not found in the passages"
            if verdict == "partial" or best_cov < 0.5:
                final = "unsupported"
                reason = "model's evidence quote not found in the passages and keyword overlap is weak"
        elif verdict == "supported":
            final, reason = "supported", "verified evidence quote"
        elif verdict == "partial":
            final, reason = "partial", out.get("missing") or "documents cover part of the topic"
        else:
            final, reason = "unsupported", out.get("missing") or "model found no supporting passage"
        src = next((p["source"] for p in passages if p["id"] == out.get("source_passage_id")), None)
        rec.update({"model_verdict": verdict, "evidence_quote": quote, "evidence_source": src, "evidence_verified": verified, "missing": out.get("missing", ""), "final": final, "reason": reason})
        topics.append(rec)
    ungroundable = [t["topic"] for t in topics if t["final"] == "unsupported"]
    partial = [t["topic"] for t in topics if t["final"] == "partial"]
    supported = [t["topic"] for t in topics if t["final"] == "supported"]
    status = "ok"
    if not supported and not partial:
        status = "blocked"
    elif len(ungroundable) > len(topics) / 2:
        status = "warning"
    return {"topics": topics, "supported": supported, "partial": partial, "ungroundable": ungroundable, "status": status}
