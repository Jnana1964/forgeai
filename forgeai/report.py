"""Stage 7: honest reporting. Scorecard plus a report that states what still fails and why."""
from __future__ import annotations


def _pct(x) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


EXPLAIN = {
    "retrieval_miss": "the passages the agent received did not contain the needed facts, so the failure is in retrieval, not in the prompt",
    "wrong_refusal": "the facts were in the passages but the agent declined",
    "hallucination": "the answer contains claims the passages do not support, or it answered a question it should have refused",
    "prompt_defect": "the facts were available but the answer was incomplete, uncited or broke the output contract",
    "infra_error": "the model call itself failed (network or provider error), so this says nothing about the agent",
}


def scorecard_md(history: list[dict]) -> str:
    L = ["| Iteration | Kept | Dev | Holdout | Overall | Fact score | Refusal acc. | Grounded | Failures by category |", "|---|---|---|---|---|---|---|---|---|"]
    for h in history:
        s = h.get("score")
        if not s:
            L.append(f"| {h['iteration']} | no change | | | | | | | {h.get('note', '')} |")
            continue
        cats = ", ".join(f"{k} {v}" for k, v in sorted(s["failure_categories"].items())) or "none"
        L.append(
            f"| {h['iteration']} | {'yes' if h['accepted'] else 'reverted'} | {s['dev_passed']}/{s['dev_total']} ({_pct(s['dev'])}) | {s['holdout_passed']}/{s['holdout_total']} ({_pct(s['holdout'])}) | {s['passed']}/{s['total']} ({_pct(s['overall'])}) | {_pct(s['mean_fact_score'])} | {_pct(s['refusal_accuracy'])} | {_pct(s['grounded_rate'])} | {cats} |"
        )
    return "\n".join(L)


def build_report(ctx: dict) -> str:
    req, ground, tools, defn = ctx["requirements"], ctx["ground"], ctx["tool_selection"], ctx["definition"]
    opt, cases, budget, models = ctx["optimization"], ctx["cases"], ctx["budget"], ctx["models"]
    final = opt["score"]
    L = [f"# ForgeAI report: {defn['name']}", ""]
    dur = f"{ctx['duration_min']:.1f} min"
    if budget["used"] == 0 and budget["cache_hits"]:
        dur += " (report regenerated from cached model responses; the original run's timing is in llm_calls.jsonl of that run)"
    L += [f"Run: `{ctx['run_dir']}`  Started: {ctx['started']}  Duration: {dur}  Mode: {ctx['mode']}", ""]
    L += ["## Verdict", ""]
    L += [
        f"Final agent (definition v{defn['lineage']['version']}) passes **{final['passed']} of {final['total']}** generated cases ({_pct(final['overall'])}): "
        f"dev {final['dev_passed']}/{final['dev_total']}, holdout {final['holdout_passed']}/{final['holdout_total']}.",
        "",
        "The holdout cases were never shown to the optimizer, so the holdout score is the better estimate of quality on new questions. "
        + (
            "No optimizer change was kept, so both numbers measure the generated baseline."
            if not any(h["accepted"] for h in opt["history"][1:])
            else "Dev and holdout are close, so the kept fixes appear to generalise."
            if final["dev"] is not None and final["holdout"] is not None and abs(final["dev"] - final["holdout"]) <= 0.15
            else "Dev and holdout differ noticeably; treat the dev score as optimistic."
        ),
        "",
        f"Loop stop reason: {opt['stop_reason']}.",
        "",
    ]
    if final.get("suspect_eval_cases"):
        L += [
            f"**Suspected eval defects:** {', '.join(final['suspect_eval_cases'])}. For these the agent's answer is grounded in the documents, but the generated test looks wrong "
            f"(an expected fact bundling details the question did not ask, or a refusal case the documents actually answer). They still count as failures above. "
            f"Excluding them the pass rate is {_pct(final['overall_excluding_suspect'])}. They were deliberately NOT shown to the critic, because tuning the agent to a broken test makes it worse.",
            "",
        ]
    L += ["## Scorecard per iteration", "", scorecard_md(opt["history"]), ""]

    L += ["## What still fails and why", ""]
    fails = [r for r in opt["results"] if not r["verdict"]["passed"]]
    if not fails:
        L += ["Every generated case passes. Be suspicious of this: the eval set was written by the same family of models and may be too easy. See limitations below.", ""]
    else:
        for r in fails:
            v = r["verdict"]
            extra = ""
            if v.get("unsupported_claims"):
                extra = f" Unsupported claim: \"{v['unsupported_claims'][0][:160]}\"."
            why = EXPLAIN.get(r["category"], "")
            if v["expected_behavior"] == "refuse":
                why = "it answered from document content although the question is out of scope" if r["category"] == "prompt_defect" else "it answered a question it should have refused, with claims the documents do not support"
            if v.get("suspect_eval_case"):
                extra += f" **Suspected eval defect:** {v['suspect_eval_case']}."
            L.append(f"* **{r['case_id']}** ({r['type']}, {r['split']}) _{r['question']}_ : category **{r['category']}**, {why}. Grader: {v.get('reason', '')}.{extra}")
        L.append("")
        cats = final["failure_categories"]
        if cats.get("retrieval_miss"):
            L.append(f"{cats['retrieval_miss']} remaining failure(s) are retrieval misses: BM25 keyword retrieval did not surface the passage. The likely remedy is a hybrid dense retriever, which this build deliberately leaves out to stay offline and deterministic.")
        if cats.get("prompt_defect") or cats.get("hallucination") or cats.get("wrong_refusal"):
            tried = any(c["kind"] == "prompt_rule" for h in opt["history"][1:] for c in h["changes"])
            real = [r for r in fails if r["category"] in ("prompt_defect", "hallucination", "wrong_refusal") and not r["verdict"].get("suspect_eval_case")]
            if not real:
                L.append("The remaining generation failures are suspected eval defects, so no prompt fix was attempted for them.")
            elif defn["learned_rules"]:
                L.append("Remaining generation failures show the small agent model's limit at following grounding and completeness rules; the learned rules reduced but did not remove them.")
            elif tried:
                L.append("Remaining generation failures show the small agent model's limit at following grounding and completeness rules; no learned rule improved the dev score enough to be kept.")
            else:
                L.append("Remaining generation failures were not targeted by a prompt fix before the loop stopped (see the stop reason above).")
        L.append("")

    L += ["## Requirements and groundability", ""]
    L += [f"* Scope: {req['scope']}", f"* Audience: {req['audience']}", f"* Tone: {req['tone']}"]
    for t in ground["topics"]:
        ev = f" Evidence ({t.get('evidence_source') or 'n/a'}): \"{t['evidence_quote'][:140]}\"" if t.get("evidence_quote") and t["evidence_verified"] else ""
        L.append(f"* Topic **{t['topic']}**: {t['final']} ({t['reason']}).{ev}")
    if ground["ungroundable"]:
        L.append(f"* **Flagged at the requirements stage:** the documents cannot support {', '.join(ground['ungroundable'])}. The agent declares these as known gaps and declines them instead of inventing answers; eval cases of type declared_gap test this.")
    L.append("")

    L += ["## Agent definition", ""]
    r = defn["retrieval"]
    L += [f"* Model: `{defn['model']['spec']}` at temperature {defn['model']['temperature']}"]
    L += [f"* Retrieval: BM25, chunk_size {r['chunk_size']}, overlap {r['chunk_overlap']}, top_k {r['top_k']}, query_expansion {r.get('query_expansion')}, CSV rows per chunk {r['csv_rows_per_chunk']}"]
    if defn["tools"]:
        for t in defn["tools"]:
            L.append(f"* Tool **{t['name']}**: {t['justification']} (evidence: \"{t['evidence']}\")")
    else:
        L.append("* Tools: none attached (the brief only needs answers from the documents)")
    for t in tools["rejected"]:
        L.append(f"* Not attached: {t['name']} ({t['stage']}: {t['reason']})")
    for w in tools["warnings"]:
        L.append(f"* Tool warning: {w}")
    if defn["learned_rules"]:
        L.append("* Learned rules added by the optimizer:")
        L += [f"  * iteration {x['iteration']} ({x['category']}): {x['rule']}" for x in defn["learned_rules"]]
    if ctx.get("tournament"):
        t = ctx["tournament"]
        cands = ", ".join("%s dev %s/%s fact score %s" % (c["style"], c["dev_passed"], c["dev_total"], _pct(c["mean_fact_score"])) for c in t["candidates"])
        L.append(f"* Prompt tournament: {cands}. Winner: **{t['winner']}** ({t['rule']}).")
    L += ["", "Full definition: `agent_definition.json`. Run it with `python -m forgeai chat " + ctx["run_dir"] + "/agent_definition.json`.", ""]

    L += ["## Change log", ""]
    for h in opt["history"][1:]:
        if h.get("note") and not h["changes"]:
            L.append(f"* Iteration {h['iteration']}: {h['note']}.")
        for ch in h["changes"]:
            L.append(f"* Iteration {h['iteration']} ({'kept' if h['accepted'] else 'reverted'}): {ch['summary'].rstrip('.')}. Why: {ch.get('diagnosis', '').rstrip('.')}. Addressed {', '.join(ch.get('addresses', []))}; fixed {', '.join(ch.get('fixed_cases', [])) or 'none'}.")
        if h.get("score"):
            L.append(f"  Score dev {_pct(h['score_before']['dev'])} -> {_pct(h['score']['dev'])}, holdout {_pct(h['score_before']['holdout'])} -> {_pct(h['score']['holdout'])}. Newly failing: {', '.join(h['newly_failing']) or 'none'}.")
    if len(opt["history"]) == 1:
        L.append("* No changes were made.")
    L.append("")

    from collections import Counter

    comp = Counter(c["type"] for c in cases)
    L += ["## Eval set", ""]
    L += [f"{len(cases)} generated cases ({', '.join(f'{k} {v}' for k, v in sorted(comp.items()))}); {sum(c['split'] == 'dev' for c in cases)} dev, {sum(c['split'] == 'holdout' for c in cases)} holdout. {ctx['rejected_count']} candidate cases were rejected by verification (see `evalset_rejections.json`).", ""]

    L += ["## Judge reliability", ""]
    L += [
        f"* LLM judge calls in the final run: {final['judge_calls']} (cases settled by deterministic checks need no judge).",
        f"* Fact level disagreements between judge and deterministic matcher: {final['judge_disagreements']} (each re graded with reversed fact order).",
        f"* Judge claims overruled because the cited passages support them: {final['judge_overrules']}.",
        f"* Agent model `{models['agent']}`, judge model `{models['judge']}`" + (" (**same model: self preference risk**)." if models["agent"] == models["judge"] else " (different models, reducing self preference)."),
        "",
    ]
    L += ["## Cost", ""]
    L += [f"* Tokens used: {budget['used']} of budget {budget['limit']}; model calls {budget['calls']}, served from cache {budget['cache_hits']}."]
    for role, b in budget["by_role"].items():
        L.append(f"* {role}: {b['tokens']} tokens, {b['calls']} calls")
    L.append("")
    L += ["## Limitations (read before trusting the numbers)", ""]
    L += [
        "* The eval set is generated by a model from the same documents; it tests what that model thought to ask. Questions that need inference across many passages are under represented.",
        "* Key fact matching is lexical with a verified LLM fallback; a correct answer phrased very differently can still be marked as missing a fact.",
        "* Retrieval is keyword based (BM25); synonyms not in the documents are a known weakness.",
        f"* {ctx['skipped_note']}",
        "",
    ]
    return "\n".join(L)
