"""Stage 6: critic and optimizer loop.

run evals -> classify every dev failure -> one targeted fix per failure category -> re-run.
At most 3 iterations. A change is kept only if the dev score does not drop; otherwise it is reverted
and the loop stops (the iteration did not pay for itself). Holdout cases are scored every iteration
but never shown to the critic, so the report can show whether fixes generalise.

Fix types (targeted, never a full regeneration):
* retrieval_miss  -> retrieval parameters: top_k from the measured rank of the gold passage,
                     then query expansion, then larger chunks.
* wrong_refusal, hallucination, prompt_defect -> one general rule appended to the learned rules
                     section, written by the critic and rejected if it leaks eval content.
* hallucination   -> also forces temperature 0 if it was higher.
"""
from __future__ import annotations

import copy
from collections import Counter
from typing import Callable

from . import prompts
from .agent_runtime import Agent, compose_system_prompt
from .judge import classify, judge_case
from .llm import AuthError, BudgetExceeded, LLMError, LLMSet, QuotaExhausted
from .textutil import fact_present, jaccard, leaks

MAX_ITERATIONS = 3
CATEGORIES = ["retrieval_miss", "wrong_refusal", "hallucination", "prompt_defect"]


def run_eval(defn: dict, base_dir, cases: list[dict], llms: LLMSet, log: Callable = print, label: str = "") -> list[dict]:
    agent = Agent(defn, base_dir, llms.agent)
    results = []
    for i, case in enumerate(cases, 1):
        try:
            resp = agent.ask(case["question"])
        except (BudgetExceeded, QuotaExhausted, AuthError):
            raise
        except LLMError as e:
            resp = {"question": case["question"], "answer": "", "refused": False, "citations": [], "cited_sources": [], "retrieved": [], "passages": [], "tool_trace": [], "contract_errors": [f"agent_error: {e}"]}
        verdict = judge_case(case, resp, llms.judge)
        cat = classify(case, verdict)
        results.append({"case_id": case["id"], "type": case["type"], "split": case["split"], "question": case["question"], "response": _slim(resp), "verdict": verdict, "category": cat})
        mark = "pass" if verdict["passed"] else f"FAIL ({cat})"
        log(f"    {label} [{i:02d}/{len(cases)}] {case['id']} {case['type']:<12} {mark}")
    return results


def _slim(resp: dict) -> dict:
    r = dict(resp)
    r.pop("passages", None)
    return r


def score(results: list[dict]) -> dict:
    def rate(rs):
        return round(sum(r["verdict"]["passed"] for r in rs) / len(rs), 3) if rs else None

    dev = [r for r in results if r["split"] == "dev"]
    hold = [r for r in results if r["split"] == "holdout"]
    types = sorted({r["type"] for r in results})
    answerable = [r for r in results if r["verdict"]["expected_behavior"] == "answer"]
    refusals = [r for r in results if r["verdict"]["expected_behavior"] == "refuse"]
    return {
        "overall": rate(results), "dev": rate(dev), "holdout": rate(hold),
        "passed": sum(r["verdict"]["passed"] for r in results), "total": len(results),
        "dev_passed": sum(r["verdict"]["passed"] for r in dev), "dev_total": len(dev),
        "holdout_passed": sum(r["verdict"]["passed"] for r in hold), "holdout_total": len(hold),
        "by_type": {t: rate([r for r in results if r["type"] == t]) for t in types},
        "failure_categories": dict(Counter(r["category"] for r in results if r["category"])),
        "mean_fact_score": round(sum(r["verdict"].get("fact_score", 0) for r in answerable) / len(answerable), 3) if answerable else None,
        "refusal_accuracy": rate(refusals),
        "false_refusals": sum(1 for r in answerable if r["verdict"]["refused"]),
        "grounded_rate": round(sum(r["verdict"].get("grounded", True) for r in results) / len(results), 3) if results else None,
        "contract_error_cases": sum(1 for r in results if r["response"]["contract_errors"]),
        "judge_calls": sum(r["verdict"].get("judge_calls", 0) for r in results),
        "judge_disagreements": sum(r["verdict"].get("judge_disagreements", 0) for r in results),
        "judge_overrules": sum(r["verdict"].get("judge_overrules", 0) for r in results),
        "suspect_eval_cases": [r["case_id"] for r in results if r["verdict"].get("suspect_eval_case")],
        "overall_excluding_suspect": rate([r for r in results if not r["verdict"].get("suspect_eval_case")]),
    }


# fixes -------------------------------------------------------------------------------------

def fix_retrieval(defn: dict, base_dir, failures: list[dict], cases: dict, llms: LLMSet) -> dict | None:
    r = defn["retrieval"]
    agent = Agent(defn, base_dir, llms.agent)
    ranks, not_found = [], []
    for f in failures:
        case = cases[f["case_id"]]
        hits = agent.index.search(case["question"], 30)
        rank = next((i for i, (c, _) in enumerate(hits) if sum(fact_present(k, c.text, 0.8) for k in case["key_facts"]) >= max(1, len(case["key_facts"]) // 2)), None)
        (ranks.append(rank) if rank is not None else not_found.append(case["id"]))
    diag = f"gold passage ranks (0 based) for {len(failures)} retrieval misses: {ranks}; not in top 30: {not_found}"
    if ranks and max(ranks) >= r["top_k"] and r["top_k"] < 10:
        new_k = min(10, max(r["top_k"] + 2, sorted(ranks)[len(ranks) // 2] + 1))
        return {"kind": "retrieval", "param": "top_k", "old": r["top_k"], "new": new_k, "diagnosis": diag}
    if not r.get("query_expansion"):
        return {"kind": "retrieval", "param": "query_expansion", "old": False, "new": True, "diagnosis": diag + "; vocabulary mismatch suspected, enabling query expansion"}
    if r["chunk_size"] < 1600:
        return {"kind": "retrieval", "param": "chunk_size", "old": r["chunk_size"], "new": int(r["chunk_size"] * 1.5), "diagnosis": diag + "; facts likely split across chunks, enlarging chunks"}
    return None


def critic_rule(defn: dict, category: str, failures: list[dict], protected: list[str], llms: LLMSet) -> tuple[dict | None, str]:
    examples = [
        {"question": f["question"], "assistant_answer": f["response"]["answer"][:600], "refused": f["response"]["refused"], "grader_notes": f["verdict"].get("reason", "")}
        for f in failures[:4]
    ]
    payload = {"category": category, "current_system_prompt": compose_system_prompt(defn), "existing_learned_rules": [r["rule"] for r in defn.get("learned_rules", [])], "failing_examples": examples}
    feedback = ""
    for attempt in range(2):
        msgs = prompts.messages("critic", payload)
        if feedback:
            msgs.append({"role": "user", "content": f"Your previous rule was rejected: {feedback}. Write a different, more general rule. JSON only."})
        try:
            out = llms.factory.chat_json(msgs, f"critic:{category}", temperature=0.2 * attempt, max_tokens=600)
        except LLMError as e:
            return None, f"critic call failed: {e}"
        rule = str(out.get("rule", "")).strip()
        problem = None
        if not rule:
            problem = "empty rule"
        elif len(rule.split()) > 45:
            problem = "longer than 45 words"
        elif any(ch.isdigit() for ch in rule):
            problem = "contains a number (looks case specific)"
        elif leaks(rule, protected):
            problem = "copies wording from the evaluation set (would overfit)"
        elif any(jaccard(rule, r["rule"]) > 0.6 for r in defn.get("learned_rules", [])):
            problem = "repeats an existing rule"
        if not problem:
            return {"kind": "prompt_rule", "category": category, "rule": rule, "diagnosis": str(out.get("diagnosis", ""))}, ""
        feedback = problem
    return None, feedback


def apply(defn: dict, changes: list[dict], iteration: int) -> dict:
    new = copy.deepcopy(defn)
    for ch in changes:
        if ch["kind"] == "retrieval":
            new["retrieval"][ch["param"]] = ch["new"]
            if ch["param"] == "chunk_size":
                new["retrieval"]["chunk_overlap"] = max(new["retrieval"]["chunk_overlap"], 200)
        elif ch["kind"] == "prompt_rule":
            new["learned_rules"].append({"rule": ch["rule"], "category": ch["category"], "iteration": iteration})
        elif ch["kind"] == "temperature":
            new["model"]["temperature"] = ch["new"]
    new["lineage"] = {"version": iteration, "parent": defn["lineage"]["version"], "changes": [c.get("summary") or c["kind"] for c in changes]}
    return new


def better(new: dict, old: dict) -> bool:
    if new["dev_passed"] != old["dev_passed"]:
        return new["dev_passed"] > old["dev_passed"]
    return (new["mean_fact_score"] or 0) > (old["mean_fact_score"] or 0) + 1e-9


PRIORITY = ["retrieval_miss", "hallucination", "wrong_refusal", "prompt_defect"]


def optimize(defn0: dict, base_dir, cases: list[dict], results0: list[dict], llms: LLMSet, save_iteration: Callable, log: Callable = print) -> dict:
    """One targeted fix per iteration, aimed at the largest fixable failure category.
    A fix that does not improve dev is reverted and that fix is not retried; the next iteration
    tries the next category. Cases flagged as suspect eval cases are never shown to the critic:
    fixing the agent to match a broken test would make it worse."""
    case_by_id = {c["id"]: c for c in cases}
    protected = [c["question"] for c in cases] + [f for c in cases for f in c["key_facts"]]
    history = [{"iteration": 0, "definition_version": 0, "score": score(results0), "changes": [], "accepted": True}]
    best_defn, best_results, best_score = defn0, results0, history[0]["score"]
    exhausted: set[str] = set()  # categories whose fix was tried and reverted (or had no fix)
    reverted_rules: list[str] = []
    stop_reason = f"reached the maximum of {MAX_ITERATIONS} iterations"
    for it in range(1, MAX_ITERATIONS + 1):
        dev_fails = [r for r in best_results if r["split"] == "dev" and not r["verdict"]["passed"]]
        fixable = [r for r in dev_fails if not r["verdict"].get("suspect_eval_case") and r["category"] in PRIORITY]
        if not dev_fails:
            stop_reason = "all dev cases pass"
            break
        by_cat: dict[str, list[dict]] = {}
        for r in fixable:
            by_cat.setdefault(r["category"], []).append(r)
        open_cats = [c for c in sorted(by_cat, key=lambda c: (-len(by_cat[c]), PRIORITY.index(c))) if c not in exhausted]
        suspects = [r["case_id"] for r in dev_fails if r["verdict"].get("suspect_eval_case")]
        log(f"  iteration {it}: fixable dev failures {dict((k, len(v)) for k, v in by_cat.items())}; suspect eval cases left alone {suspects}")
        if not open_cats:
            stop_reason = f"no untried fix for the remaining dev failures at iteration {it}" + (f" (remaining dev failures include suspect eval cases {suspects})" if suspects else "")
            break
        cat = open_cats[0]
        changes: list[dict] = []
        try:
            if cat == "retrieval_miss":
                ch = fix_retrieval(best_defn, base_dir, by_cat[cat], case_by_id, llms)
                if ch:
                    ch["summary"] = f"retrieval.{ch['param']}: {ch['old']} -> {ch['new']}"
                    changes.append(ch)
            else:
                probe = {**best_defn, "learned_rules": best_defn.get("learned_rules", []) + [{"rule": r} for r in reverted_rules]}
                ch, why = critic_rule(probe, cat, by_cat[cat], protected, llms)
                if ch:
                    ch["summary"] = f"learned rule for {cat}: {ch['rule']}"
                    changes.append(ch)
                else:
                    log(f"    critic rule for {cat} rejected: {why}")
                if cat == "hallucination" and best_defn["model"]["temperature"] > 0:
                    changes.append({"kind": "temperature", "old": best_defn["model"]["temperature"], "new": 0.0, "summary": "model.temperature -> 0", "diagnosis": "hallucinations at non zero temperature"})
        except (BudgetExceeded, QuotaExhausted) as e:
            stop_reason = f"stopped by budget or quota before iteration {it}: {e}"
            break
        for ch in changes:
            ch["category"] = cat
            ch["addresses"] = [r["case_id"] for r in by_cat[cat]]
        if not changes:
            exhausted.add(cat)
            history.append({"iteration": it, "definition_version": None, "changes": [], "accepted": False, "score": None, "note": f"no valid fix could be produced for {cat}"})
            continue
        for ch in changes:
            log(f"    change: {ch['summary']}")
        cand = apply(best_defn, changes, it)
        try:
            res = run_eval(cand, base_dir, cases, llms, log, label=f"iter {it}")
        except (BudgetExceeded, QuotaExhausted) as e:
            stop_reason = f"stopped by budget or quota during iteration {it}: {e}"
            history.append({"iteration": it, "definition_version": it, "score": None, "changes": changes, "accepted": False, "note": "incomplete: " + str(e)})
            break
        sc = score(res)
        fixed = {r["case_id"] for r in res if r["verdict"]["passed"]} - {r["case_id"] for r in best_results if r["verdict"]["passed"]}
        broke = {r["case_id"] for r in best_results if r["verdict"]["passed"]} - {r["case_id"] for r in res if r["verdict"]["passed"]}
        for ch in changes:
            ch["fixed_cases"] = sorted(set(ch.get("addresses", [])) & fixed)
        accepted = better(sc, best_score)
        entry = {
            "iteration": it, "definition_version": it, "target_category": cat, "changes": changes, "accepted": accepted,
            "score_before": {"dev": best_score["dev"], "holdout": best_score["holdout"], "overall": best_score["overall"]},
            "score": sc, "newly_passing": sorted(fixed), "newly_failing": sorted(broke),
        }
        history.append(entry)
        save_iteration(it, cand, res, entry)
        log(f"  iteration {it}: dev {best_score['dev']} -> {sc['dev']}, holdout {best_score['holdout']} -> {sc['holdout']} ({'kept' if accepted else 'REVERTED'})")
        if accepted:
            best_defn, best_results, best_score = cand, res, sc
        else:
            exhausted.add(cat)
            reverted_rules += [c["rule"] for c in changes if c["kind"] == "prompt_rule"]
            recent = [h for h in history[1:] if h.get("score")][-2:]
            if len(recent) == 2 and not any(h["accepted"] for h in recent):
                stop_reason = f"two consecutive iterations did not improve the dev score (last at iteration {it}); stopped early because further fixes were not paying for themselves"
                break
    return {"definition": best_defn, "results": best_results, "score": best_score, "history": history, "stop_reason": stop_reason}
