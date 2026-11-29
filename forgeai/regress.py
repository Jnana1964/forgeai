"""Stretch goal: regression mode.

Documents changed? Regenerate the agent from the SAME approved requirements over the new documents,
re-run the OLD eval set, and report what broke. Old cases whose key facts no longer appear in the
new documents are flagged as stale (the document changed, not the agent).
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import generator, guard
from .config import Settings
from .documents import chunk_documents, load_folder, suggest_retrieval
from .llm import LLMSet
from .optimizer import run_eval, score
from .retrieval import BM25Index
from .textutil import fact_present


def run_regression(old_run: str | Path, new_docs: str | Path, out_dir: str | Path, settings: Settings, log=print) -> dict:
    old, out = Path(old_run), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if (out / "documents").exists():
        shutil.rmtree(out / "documents")
    shutil.copytree(new_docs, out / "documents")
    llms = LLMSet(settings, out / "llm_calls.jsonl")
    req_full = json.loads((old / "03_requirements.json").read_text(encoding="utf-8"))
    req = {k: v for k, v in req_full.items() if k not in ("ungroundable_topics", "partially_supported_topics")}
    old_defn = json.loads((old / "agent_definition.json").read_text(encoding="utf-8"))
    cases = json.loads((old / "06_evalset.json").read_text(encoding="utf-8"))["cases"]
    old_results = {r["case_id"]: r for r in json.loads((old / "final_results.json").read_text(encoding="utf-8"))}
    docs, _ = load_folder(out / "documents")
    ground = guard.check(llms, req, BM25Index(chunk_documents(docs, 800, 120, 5)))
    tool_sel = {"accepted": [{"name": t["name"], "justification": t["justification"], "evidence": t["evidence"], "usage": generator.TOOL_USAGE[t["name"]]} for t in old_defn["tools"]], "rejected": [], "warnings": []}
    retrieval = {**suggest_retrieval(docs), **{k: old_defn["retrieval"][k] for k in ("top_k", "query_expansion")}}
    new_defn = generator.build_definition(req, ground, old_defn["prompt_sections"], tool_sel, retrieval, old_defn["model"]["spec"], old_defn.get("prompt_style", "concise_strict"), old_defn["brief"])
    new_defn["learned_rules"] = old_defn.get("learned_rules", [])
    (out / "agent_definition.json").write_text(json.dumps(new_defn, indent=2), encoding="utf-8")
    all_text = "\n".join(d.text for d in docs)
    stale = [c["id"] for c in cases if c["key_facts"] and not all(fact_present(f, all_text, 0.8) for f in c["key_facts"])]
    log(f"regression: {len(cases)} old cases, {len(stale)} stale (facts no longer in documents)")
    res = run_eval(new_defn, out, cases, llms, log, label="regress")
    rows, broke, fixed = [], [], []
    for r in res:
        was = old_results.get(r["case_id"], {}).get("verdict", {}).get("passed")
        now = r["verdict"]["passed"]
        status = "stale" if r["case_id"] in stale else ("broke" if was and not now else "fixed" if now and was is False else "same")
        (broke if status == "broke" else fixed if status == "fixed" else []).append(r["case_id"])
        rows.append({"case_id": r["case_id"], "question": r["question"], "before": was, "after": now, "status": status, "category": r["category"]})
    sc = score(res)
    rep = {"old_run": str(old), "new_documents": str(new_docs), "score": sc, "broke": broke, "fixed": fixed, "stale": stale, "new_declared_gaps": ground["ungroundable"], "cases": rows}
    (out / "regression_report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    md = [f"# Regression report", "", f"Old run `{old}` vs new documents `{new_docs}`.", "", f"* Now passing {sc['passed']}/{sc['total']}", f"* Broke: {', '.join(broke) or 'none'}", f"* Fixed: {', '.join(fixed) or 'none'}", f"* Stale cases (facts removed from documents): {', '.join(stale) or 'none'}", f"* Declared gaps with new documents: {', '.join(ground['ungroundable']) or 'none'}", "", "| Case | Before | After | Status | Question |", "|---|---|---|---|---|"]
    md += [f"| {r['case_id']} | {r['before']} | {r['after']} | {r['status']} | {r['question']} |" for r in rows]
    (out / "REGRESSION.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    log(f"regression done: broke {broke}, fixed {fixed}, stale {stale}")
    return rep
