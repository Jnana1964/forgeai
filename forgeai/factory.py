"""Orchestrates one unattended (or interactive) factory run and writes every artifact to disk.

Artifacts in the run folder:
  input_brief.txt, documents/                copies of the inputs, so the run is self contained
  01_inventory.json                          what was found in the folder
  02_intake.json                             clarifying questions and answers (requester or assumed)
  03_requirements.json / requirements.md     structured requirements incl. groundability flags
  04_groundability.json                      per topic verdict, evidence, verification
  05_tool_selection.json                     proposed, attached and rejected tools with reasons
  agent_definition.v0.json                   first generated definition
  06_evalset.json / evalset_rejections.json  generated cases and rejected candidates
  iterations/iter_N/                         definition, results and change record per iteration
  07_iteration_log.json                      every change: what, why, which failures, score before/after
  08_scorecard.json / scorecard.md           per iteration scores
  agent_definition.json                      the final agent (load it with the chat runner)
  REPORT.md                                  honest final report
  llm_calls.jsonl                            one line per model call
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import time
from pathlib import Path
from typing import Callable

from . import evalgen, generator, guard, intake
from .config import Settings
from .documents import chunk_documents, inventory, load_folder, suggest_retrieval
from .llm import BudgetExceeded, LLMSet, QuotaExhausted
from .optimizer import optimize, run_eval, score
from .report import build_report, scorecard_md
from .retrieval import BM25Index


class FactoryBlocked(RuntimeError):
    pass


def _dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def run_factory(
    brief: str,
    docs_dir: str | Path,
    out_dir: str | Path,
    settings: Settings,
    ask: Callable[[dict], str] | None = None,
    approve: Callable[[Path], bool] | None = None,
    tournament: bool = False,
    seed: int = 7,
    log: Callable[[str], None] = print,
) -> dict:
    t0 = time.time()
    started = dt.datetime.now().isoformat(timespec="seconds")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "input_brief.txt").write_text(brief.strip() + "\n", encoding="utf-8")
    doc_copy = out / "documents"
    if Path(docs_dir).resolve() != doc_copy.resolve():
        if doc_copy.exists():
            shutil.rmtree(doc_copy)
        shutil.copytree(docs_dir, doc_copy)
    calls_log = out / "llm_calls.jsonl"
    if calls_log.exists():
        calls_log.unlink()
    llms = LLMSet(settings, calls_log)
    mode = "interactive" if ask else "unattended"
    log(f"ForgeAI run -> {out}  ({mode}; factory {llms.factory.name}, agent {llms.agent.name}, judge {llms.judge.name})")

    # 0. inventory ----------------------------------------------------------------------
    docs, skipped = load_folder(doc_copy)
    if not docs:
        raise FactoryBlocked(f"No readable documents in {docs_dir}. Skipped: {skipped}")
    inv = inventory(docs, skipped)
    _dump(out / "01_inventory.json", inv)
    log(f"[1/7] inventory: {len(docs)} documents, {len(skipped)} skipped")

    # 1. intake -------------------------------------------------------------------------
    transcript = intake.interview(llms, brief, inv, ask)
    _dump(out / "02_intake.json", {"mode": mode, "max_questions": intake.MAX_QUESTIONS, "transcript": transcript})
    req = intake.write_requirements(llms, brief, inv, transcript)
    log(f"[2/7] intake: {len(transcript)} questions; {len(req['must_answer_topics'])} must answer topics")

    # 2. groundability guard ------------------------------------------------------------------
    gindex = BM25Index(chunk_documents(docs, 800, 120, 5))
    ground = guard.check(llms, req, gindex)
    req_path = out / "03_requirements.json"
    _dump(req_path, {**req, "ungroundable_topics": ground["ungroundable"], "partially_supported_topics": ground["partial"]})
    _dump(out / "04_groundability.json", ground)
    (out / "requirements.md").write_text(intake.requirements_markdown(req, transcript, ground), encoding="utf-8")
    log(f"[3/7] groundability: supported {len(ground['supported'])}, partial {len(ground['partial'])}, NOT supported {len(ground['ungroundable'])} {ground['ungroundable']}")
    if approve is not None:  # stretch goal: human checkpoint
        if not approve(out / "requirements.md"):
            raise FactoryBlocked("Requester did not approve the requirements.")
        edited = json.loads(req_path.read_text(encoding="utf-8"))
        edited_req = {k: edited[k] for k in req}
        if edited_req != req:
            log("      requirements edited by the requester; re-running the groundability guard")
            req = edited_req
            ground = guard.check(llms, req, gindex)
            _dump(req_path, {**req, "ungroundable_topics": ground["ungroundable"], "partially_supported_topics": ground["partial"]})
            _dump(out / "04_groundability.json", ground)
            (out / "requirements.md").write_text(intake.requirements_markdown(req, transcript, ground), encoding="utf-8")
    if ground["status"] == "blocked":
        raise FactoryBlocked("None of the must answer topics is supported by the documents. Refusing to generate an agent that would hallucinate. See 04_groundability.json.")
    if ground["status"] == "warning":
        log("      WARNING: most requested topics are not supported by the documents; the agent will decline them")

    # 3. agent generation ---------------------------------------------------------------------
    tool_sel = generator.select_tools(llms, req, brief, transcript, inv, docs, ground)
    _dump(out / "05_tool_selection.json", tool_sel)
    retrieval = suggest_retrieval(docs)
    styles = list(generator.STYLES) if tournament else ["concise_strict"]
    candidates = {}
    for style in styles:
        sections = generator.write_sections(llms, req, style)
        candidates[style] = generator.build_definition(req, ground, sections, tool_sel, retrieval, settings.agent_model, style, brief)
    log(f"[4/7] agent generated: tools {[t['name'] for t in tool_sel['accepted']] or 'none'}; retrieval {retrieval}" + (f"; tournament candidates {styles}" if tournament else ""))

    # 4. eval generation --------------------------------------------------------------------------
    cases, rejected = evalgen.generate(llms, req, ground, docs, inv, seed=seed, log=log)
    _dump(out / "06_evalset.json", {"generated_at": dt.datetime.now().isoformat(timespec="seconds"), "generator_model": llms.factory.name, "prompts": "see prompts/eval_*.md", "cases": cases})
    _dump(out / "evalset_rejections.json", rejected)
    log(f"[5/7] eval set: {len(cases)} cases ({sum(c['split'] == 'dev' for c in cases)} dev / {sum(c['split'] == 'holdout' for c in cases)} holdout), {len(rejected)} candidates rejected")

    # 5. baseline eval (and tournament) ----------------------------------------------------------
    dev_cases = [c for c in cases if c["split"] == "dev"]
    hold_cases = [c for c in cases if c["split"] == "holdout"]
    tourn = None
    if tournament:
        rows = []
        for style, d in candidates.items():
            res = run_eval(d, out, dev_cases, llms, log, label=f"tournament {style}")
            sc = score(res)
            rows.append({"style": style, "dev_passed": sc["dev_passed"], "dev_total": sc["dev_total"], "mean_fact_score": sc["mean_fact_score"], "prompt_chars": len(d["system_prompt"]), "results": res})
        rows.sort(key=lambda r: (-r["dev_passed"], -(r["mean_fact_score"] or 0), r["prompt_chars"]))
        win = rows[0]
        tourn = {"candidates": [{k: v for k, v in r.items() if k != "results"} for r in rows], "winner": win["style"], "rule": "most dev passes, then higher fact score, then shorter prompt; pointwise scores only (no pairwise judging, so no position bias)"}
        _dump(out / "tournament.json", tourn)
        defn0 = candidates[win["style"]]
        results0 = win["results"] + run_eval(defn0, out, hold_cases, llms, log, label="holdout")
    else:
        defn0 = candidates["concise_strict"]
        results0 = run_eval(defn0, out, cases, llms, log, label="iter 0")
    _dump(out / "agent_definition.v0.json", defn0)
    _dump(out / "iterations" / "iter_0" / "definition.json", defn0)
    _dump(out / "iterations" / "iter_0" / "results.json", results0)
    s0 = score(results0)
    log(f"[6/7] baseline: dev {s0['dev_passed']}/{s0['dev_total']}, holdout {s0['holdout_passed']}/{s0['holdout_total']}")

    # 6. critic / optimizer loop ------------------------------------------------------------------
    def save_iteration(it, d, res, entry):
        _dump(out / "iterations" / f"iter_{it}" / "definition.json", d)
        _dump(out / "iterations" / f"iter_{it}" / "results.json", res)
        _dump(out / "iterations" / f"iter_{it}" / "change.json", entry)

    opt = optimize(defn0, out, cases, results0, llms, save_iteration, log)
    final = opt["definition"]
    _dump(out / "agent_definition.json", final)
    _dump(out / "07_iteration_log.json", {"stop_reason": opt["stop_reason"], "iterations": opt["history"]})
    _dump(out / "08_scorecard.json", [{"iteration": h["iteration"], "accepted": h["accepted"], "score": h.get("score")} for h in opt["history"]])
    (out / "scorecard.md").write_text("# Scorecard\n\n" + scorecard_md(opt["history"]) + "\n", encoding="utf-8")
    _dump(out / "final_results.json", opt["results"])

    # 7. report -------------------------------------------------------------------------------
    ctx = {
        "requirements": req, "ground": ground, "tool_selection": tool_sel, "definition": final, "optimization": opt, "cases": cases,
        "budget": llms.budget.summary(), "models": llms.describe(), "run_dir": str(out).replace("\\", "/"), "started": started,
        "duration_min": (time.time() - t0) / 60, "mode": mode, "tournament": tourn, "rejected_count": len(rejected),
        "skipped_note": ("Files not read: " + "; ".join(skipped)) if skipped else "Every file in the folder was read.",
    }
    (out / "REPORT.md").write_text(build_report(ctx), encoding="utf-8")
    summary = {"run_dir": str(out), "final_score": opt["score"], "stop_reason": opt["stop_reason"], "budget": llms.budget.summary(), "models": llms.describe()}
    _dump(out / "run_summary.json", summary)
    log(f"[7/7] done in {(time.time() - t0) / 60:.1f} min: final {opt['score']['passed']}/{opt['score']['total']} ({opt['stop_reason']}). Report: {out / 'REPORT.md'}")
    return summary


__all__ = ["run_factory", "FactoryBlocked", "BudgetExceeded", "QuotaExhausted"]
