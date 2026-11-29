"""Stage 5: judge. Deterministic checks first, LLM judge only where they cannot decide.

Defences against known LLM judge failure modes:
* self preference: the judge model is configured separately from the agent model; the report warns if
  they are the same. The judge never sees which model wrote the answer.
* verbosity bias: grading is per atomic fact with a quote that must be found verbatim in the answer; a
  longer answer earns nothing extra, and unsupported claims are penalised.
* position bias: grading is pointwise (no A versus B comparisons, even in the prompt tournament). When
  the judge and the deterministic matcher disagree on a fact, the judge is asked again with the fact
  list reversed, and a fact counts as judge confirmed only if both orderings confirm it.
* hallucinating judge: every quote it gives (fact evidence or unsupported claim) is string verified; an
  "unsupported" claim that is in fact well covered by the passages is overruled and logged.
"""
from __future__ import annotations

from . import prompts
from .llm import LLMError, LLM
from .textutil import coverage, fact_present, numbers, quote_in, sentences

PASS_FACT_SCORE = 0.67


def _det_grounded(answer: str, passages_text: str) -> tuple[bool, list[str]]:
    """Cheap grounding test: every substantive sentence must be mostly covered by the passages."""
    weak = []
    for s in sentences(answer):
        if len(s.split()) < 5:
            continue
        if coverage(s, passages_text) < 0.6:
            weak.append(s)
    return (not weak), weak


def _ask_judge(judge: LLM, case: dict, answer: str, passages: list[dict], facts_order: list[int], tool_trace: list[dict] | None = None) -> dict:
    payload = {
        "question": case["question"],
        "expected_facts": [{"id": i + 1, "fact": case["key_facts"][i]} for i in facts_order],
        "answer": answer,
        "passages": [{"id": p["id"], "text": p["text"]} for p in passages]
        + [{"id": f"T{i + 1}", "text": f"tool {t['tool']} called with {t.get('args')} returned {t.get('result')}"} for i, t in enumerate(tool_trace or [])],
    }
    return judge.chat_json(prompts.messages("judge", payload), "judge", max_tokens=900)


def judge_case(case: dict, resp: dict, judge: LLM) -> dict:
    answer = resp["answer"] or ""
    cited = [p for p in resp["passages"] if p["id"] in resp["citations"]] or resp["passages"]
    context_text = "\n".join(p["text"] for p in resp["passages"]) + "\n" + "\n".join(str(t.get("result")) for t in resp["tool_trace"])
    cited_text = "\n".join(p["text"] for p in cited) + "\n" + "\n".join(str(t.get("result")) for t in resp["tool_trace"])
    v = {
        "case_id": case["id"], "expected_behavior": case["expected_behavior"], "refused": resp["refused"],
        "contract_errors": resp["contract_errors"], "judge_calls": 0, "judge_disagreements": 0, "judge_overrules": 0,
    }

    # facts the agent could have seen: used to tell retrieval misses from generation errors
    v["facts_in_context"] = [fact_present(f, context_text, 0.8) for f in case["key_facts"]]
    v["expected_source_retrieved"] = any(r["source"] in case["expected_sources"] for r in resp["retrieved"]) if case["expected_sources"] else None

    if case["expected_behavior"] == "refuse":
        if resp["refused"]:
            v.update({"passed": True, "grounded": True, "unsupported_claims": [], "reason": "correctly refused"})
            return v
        ok, weak = _det_grounded(answer, context_text)
        claims = weak
        if not ok:
            try:
                out = _ask_judge(judge, {**case, "key_facts": []}, answer, resp["passages"], [], resp["tool_trace"])
                v["judge_calls"] += 1
                claims = [c for c in out.get("unsupported_claims") or [] if quote_in(str(c), answer)] or weak
            except LLMError:
                pass
        v.update({"passed": False, "grounded": ok and not claims, "unsupported_claims": claims, "reason": "answered a question it should have refused"})
        if v["grounded"] and resp["citations"]:
            v["suspect_eval_case"] = "the answer is fully supported by cited passages, so this refusal case may actually be answerable"
        return v

    # expected answer ------------------------------------------------------------------
    if resp["refused"]:
        v.update({"passed": False, "grounded": True, "facts": [{"fact": f, "final": False} for f in case["key_facts"]], "fact_score": 0.0, "unsupported_claims": [], "reason": "refused an answerable question"})
        return v

    det = [fact_present(f, answer) for f in case["key_facts"]]
    det_ground, weak = _det_grounded(answer, cited_text)
    judge_facts = [None] * len(det)
    claims: list[str] = []
    if all(det) and det_ground:
        final = det  # deterministic checks are conclusive, no judge call needed
    else:
        order = list(range(len(det)))
        try:
            out = _ask_judge(judge, case, answer, resp["passages"], order, resp["tool_trace"])
            v["judge_calls"] += 1
            j1 = _judge_fact_flags(out, order, answer)
            claims = [str(c) for c in out.get("unsupported_claims") or [] if quote_in(str(c), answer)]
            disagree = [i for i in order if j1[i] != det[i]]
            if disagree:
                v["judge_disagreements"] = len(disagree)
                rev = list(reversed(order))
                out2 = _ask_judge(judge, case, answer, resp["passages"], rev, resp["tool_trace"])
                v["judge_calls"] += 1
                j2 = _judge_fact_flags(out2, rev, answer)
                judge_facts = [bool(j1[i] and j2[i]) for i in order]
            else:
                judge_facts = j1
        except LLMError as e:
            v["judge_error"] = str(e)
            judge_facts = [False] * len(det)
        final = [bool(d or j) for d, j in zip(det, judge_facts)]
    # overrule judge claims that the cited passages clearly support
    kept = []
    for c in claims:
        if coverage(c, cited_text) >= 0.85:
            v["judge_overrules"] += 1
        else:
            kept.append(c)
    if not claims and not det_ground and v["judge_calls"] == 0:
        kept = weak
    grounded = not kept
    score = sum(final) / len(final) if final else 0.0
    source_ok = bool(set(resp["cited_sources"]) & set(case["expected_sources"])) or any(t["tool"] == "csv_lookup" for t in resp["tool_trace"])
    hard_errors = [e for e in resp["contract_errors"] if e in ("invalid_json",) or e.startswith("invented_citation")]
    passed = score >= PASS_FACT_SCORE and grounded and source_ok and not hard_errors
    reasons = []
    if score < PASS_FACT_SCORE:
        reasons.append(f"missing key facts ({sum(final)}/{len(final)})")
    if not grounded:
        reasons.append("unsupported claims")
    if not source_ok:
        reasons.append("did not cite the expected source")
    if hard_errors:
        reasons.append("contract violation: " + ", ".join(hard_errors))
    if not passed and grounded and source_ok and not hard_errors and score < PASS_FACT_SCORE:
        missing = [f for f, fl in zip(case["key_facts"], final) if not fl]
        if missing and all(numbers(f) and (numbers(f) & numbers(answer)) and not numbers(f) <= numbers(answer) for f in missing):
            v["suspect_eval_case"] = "the answer gives part of the expected fact's numbers and is grounded; the expected fact likely bundles details the question did not ask for"
    v.update({
        "passed": passed, "grounded": grounded, "unsupported_claims": kept, "source_ok": source_ok, "fact_score": round(score, 2),
        "facts": [{"fact": f, "deterministic": d, "judge": j, "final": fl} for f, d, j, fl in zip(case["key_facts"], det, judge_facts, final)],
        "reason": "passed" if passed else "; ".join(reasons),
    })
    return v


def _judge_fact_flags(out: dict, order: list[int], answer: str) -> dict[int, bool]:
    flags = {i: False for i in order}
    for item in out.get("facts") or []:
        try:
            pos = int(item.get("id")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= pos < len(order):
            quote = str(item.get("answer_quote") or "")
            flags[order[pos]] = bool(item.get("present")) and quote_in(quote, answer)  # unverifiable quote = not present
    return flags


def classify(case: dict, v: dict) -> str | None:
    """Map a failed case to exactly one category the optimizer knows how to fix."""
    if v["passed"]:
        return None
    if any(str(e).startswith("agent_error") for e in v.get("contract_errors", [])):
        return "infra_error"  # the model call failed; not an agent behaviour, never sent to the critic
    if case["expected_behavior"] == "refuse":
        return "hallucination" if not v.get("grounded", True) else "prompt_defect"
    if not all(v.get("facts_in_context") or [False]):
        return "retrieval_miss"
    if v["refused"]:
        return "wrong_refusal"
    if not v.get("grounded", True):
        return "hallucination"
    return "prompt_defect"
