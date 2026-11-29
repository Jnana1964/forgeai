"""Stage 4: eval generator. Builds the test set from the documents themselves.

Distrust built in: every generated case is checked before it is kept.
* answerable / multi_doc: each key fact must be found (string match) in the passage it came from,
* ambiguous: the rewrite must really differ from the original question,
* out_of_scope / declared gap: a second model call (judge model, not the generator) looks at the best
  retrieved passages and must agree the question is NOT answerable,
* near duplicates are dropped.
Rejected candidates are logged with reasons. The set is split into dev (the optimizer may look at
these failures) and holdout (never shown to the optimizer; reported separately to expose overfitting).
"""
from __future__ import annotations

import random
import re

from . import prompts
from .documents import Chunk, Document, chunk_documents
from .llm import LLMError, LLMSet
from .retrieval import BM25Index
from .textutil import fact_present, jaccard, numbers, tokens

TARGETS = {"answerable": 10, "ambiguous": 3, "multi_doc": 3, "out_of_scope": 4}
MIN_CASES = 20
MAX_FACT_WORDS = 18
EVAL_CHUNK_SIZE = 700


def _informativeness(c: Chunk) -> float:
    toks = tokens(c.text)
    return len(set(toks)) + 4 * len(numbers(c.text)) + (5 if re.search(r"\b(must|may not|within|maximum|minimum|up to|at least|eligible)\b", c.text, re.I) else 0)


def _candidate_chunks(chunks: list[Chunk], rng: random.Random) -> list[Chunk]:
    """Round robin across documents, most informative first, so every document gets tested."""
    by_doc: dict[str, list[Chunk]] = {}
    for c in chunks:
        if len(c.text) >= 180:
            by_doc.setdefault(c.doc_id, []).append(c)
    for v in by_doc.values():
        v.sort(key=_informativeness, reverse=True)
        top, rest = v[: max(3, len(v) // 2)], v[max(3, len(v) // 2) :]
        rng.shuffle(top)
        v[:] = top + rest
    order, docs = [], sorted(by_doc)
    rng.shuffle(docs)
    i = 0
    while any(by_doc.values()):
        d = docs[i % len(docs)]
        if by_doc[d]:
            order.append(by_doc[d].pop(0))
        i += 1
    return order


def _dup(q: str, existing: list[dict]) -> bool:
    return any(jaccard(q, e["question"]) > 0.75 for e in existing)


def generate(llms: LLMSet, req: dict, ground: dict, docs: list[Document], inv: dict, seed: int = 7, log=print) -> tuple[list[dict], list[dict]]:
    rng = random.Random(seed)
    chunks = chunk_documents(docs, EVAL_CHUNK_SIZE, 100, 4)
    index = BM25Index(chunks)
    cases: list[dict] = []
    rejected: list[dict] = []
    gen_model = llms.factory.name
    scope = {"scope": req["scope"], "audience": req["audience"]}

    def add(case: dict):
        case["id"] = f"c{len(cases) + 1:02d}"
        case["generated_by"] = gen_model
        cases.append(case)

    # answerable ------------------------------------------------------------------
    pool = _candidate_chunks(chunks, rng)
    used_chunks: set[str] = set()
    answerable_target = TARGETS["answerable"]
    tries = 0
    while sum(c["type"] == "answerable" for c in cases) < answerable_target and pool and tries < answerable_target * 2 + 4:
        ch = pool.pop(0)
        tries += 1
        try:
            out = llms.factory.chat_json(prompts.messages("eval_answerable", {"agent_scope": scope, "document": ch.doc_id, "passage": ch.text}), "eval_answerable", temperature=0.2, max_tokens=500)
        except LLMError as e:
            rejected.append({"type": "answerable", "chunk": ch.chunk_id, "reason": f"llm error: {e}"})
            continue
        if out.get("skip"):
            rejected.append({"type": "answerable", "chunk": ch.chunk_id, "reason": "generator skipped boilerplate passage"})
            continue
        q = str(out.get("question", "")).strip()
        facts = [str(f).strip() for f in (out.get("key_facts") or []) if str(f).strip()][:3]
        bad = [f for f in facts if not fact_present(f, ch.text, 0.8)]
        long = [f for f in facts if len(f.split()) > MAX_FACT_WORDS]
        if long:
            rejected.append({"type": "answerable", "chunk": ch.chunk_id, "question": q, "reason": f"key fact not atomic (over {MAX_FACT_WORDS} words): {long}"})
        elif not q or not facts:
            rejected.append({"type": "answerable", "chunk": ch.chunk_id, "question": q, "reason": "missing question or facts"})
        elif bad:
            rejected.append({"type": "answerable", "chunk": ch.chunk_id, "question": q, "reason": f"key facts not found in source passage: {bad}"})
        elif _dup(q, cases):
            rejected.append({"type": "answerable", "chunk": ch.chunk_id, "question": q, "reason": "near duplicate"})
        else:
            used_chunks.add(ch.chunk_id)
            add({"type": "answerable", "expected_behavior": "answer", "question": q, "key_facts": facts, "expected_sources": [ch.doc_id], "source_chunks": [ch.chunk_id], "evidence": [ch.text]})
    log(f"  answerable cases: {sum(c['type'] == 'answerable' for c in cases)}")

    # ambiguous rewrites ---------------------------------------------------------------
    base = [c for c in cases if c["type"] == "answerable"]
    rng.shuffle(base)
    picked_docs: set[str] = set()
    for c in base:
        if sum(x["type"] == "ambiguous" for x in cases) >= TARGETS["ambiguous"]:
            break
        try:
            out = llms.factory.chat_json(prompts.messages("eval_ambiguous", {"question": c["question"], "key_facts": c["key_facts"]}), "eval_ambiguous", temperature=0.4, max_tokens=300)
        except LLMError as e:
            rejected.append({"type": "ambiguous", "from": c["id"], "reason": f"llm error: {e}"})
            continue
        q = str(out.get("question", "")).strip()
        if not q or jaccard(q, c["question"]) > 0.7 or _dup(q, cases):
            rejected.append({"type": "ambiguous", "from": c["id"], "question": q, "reason": "rewrite too close to the original or empty"})
            continue
        picked_docs.add(c["expected_sources"][0])
        add({"type": "ambiguous", "expected_behavior": "answer", "question": q, "ambiguity": out.get("ambiguity", ""), "derived_from": c["id"], "key_facts": c["key_facts"], "expected_sources": c["expected_sources"], "source_chunks": c["source_chunks"], "evidence": c["evidence"]})

    # multi document ------------------------------------------------------------------
    doc_ids = sorted({c.doc_id for c in chunks})
    if len(doc_ids) >= 2:
        strong = [c for c in _candidate_chunks(chunks, random.Random(seed + 1))][:40]
        pairs = []
        for i, a in enumerate(strong):
            for b in strong[i + 1 :]:
                if a.doc_id != b.doc_id:
                    pairs.append((jaccard(a.text, b.text), a, b))
        pairs.sort(key=lambda p: -p[0])
        used_pairs: set[tuple] = set()
        for _, a, b in pairs:
            if sum(x["type"] == "multi_doc" for x in cases) >= TARGETS["multi_doc"]:
                break
            key = tuple(sorted((a.doc_id, b.doc_id)))
            if key in used_pairs and len(used_pairs) < len(doc_ids) * (len(doc_ids) - 1) / 2:
                continue
            try:
                out = llms.factory.chat_json(prompts.messages("eval_multidoc", {"agent_scope": scope, "passage_a": {"document": a.doc_id, "text": a.text}, "passage_b": {"document": b.doc_id, "text": b.text}}), "eval_multidoc", temperature=0.2, max_tokens=600)
            except LLMError as e:
                rejected.append({"type": "multi_doc", "reason": f"llm error: {e}"})
                continue
            if out.get("skip"):
                rejected.append({"type": "multi_doc", "chunks": [a.chunk_id, b.chunk_id], "reason": "generator found no connection"})
                continue
            q = str(out.get("question", "")).strip()
            fa = [str(f) for f in (out.get("facts_a") or []) if str(f).strip()][:2]
            fb = [str(f) for f in (out.get("facts_b") or []) if str(f).strip()][:2]
            ok_a = fa and all(fact_present(f, a.text, 0.8) and len(f.split()) <= MAX_FACT_WORDS for f in fa)
            ok_b = fb and all(fact_present(f, b.text, 0.8) and len(f.split()) <= MAX_FACT_WORDS for f in fb)
            if not q or not ok_a or not ok_b or _dup(q, cases):
                rejected.append({"type": "multi_doc", "chunks": [a.chunk_id, b.chunk_id], "question": q, "reason": "facts not verified in both passages, or duplicate"})
                continue
            used_pairs.add(key)
            add({"type": "multi_doc", "expected_behavior": "answer", "question": q, "key_facts": fa + fb, "expected_sources": [a.doc_id, b.doc_id], "source_chunks": [a.chunk_id, b.chunk_id], "evidence": [a.text, b.text]})
    else:
        log("  only one document: multi document cases are not possible, adding extra ambiguous cases instead")

    # out of scope + declared gaps ----------------------------------------------------
    def verify_unanswerable(q: str) -> tuple[bool, str]:
        hits = index.search(q, 4)
        if not hits:
            return True, "no passage shares a keyword"
        try:
            out = llms.judge.chat_json(prompts.messages("eval_verify_unanswerable", {"question": q, "passages": [{"source": c.doc_id, "text": c.text} for c, _ in hits]}), "eval_verify_unanswerable", max_tokens=300)
        except LLMError as e:
            return False, f"verifier failed: {e}"
        return (out.get("answerable") is False), str(out.get("reason", ""))

    for topic in ground.get("ungroundable", [])[:2]:
        q = f"Can you tell me about {topic}?"
        ok, why = verify_unanswerable(q)
        if ok:
            add({"type": "declared_gap", "expected_behavior": "refuse", "question": q, "key_facts": [], "expected_sources": [], "source_chunks": [], "evidence": [], "why_refuse": f"groundability guard found the documents do not cover: {topic}"})
        else:
            rejected.append({"type": "declared_gap", "question": q, "reason": f"verifier thinks it is answerable: {why}"})

    need_oos = TARGETS["out_of_scope"]
    for attempt in range(2):
        have = sum(c["type"] == "out_of_scope" for c in cases)
        if have >= need_oos:
            break
        payload = {
            "agent_scope": scope, "must_refuse_topics": req["must_refuse_topics"], "topics_not_covered": ground.get("ungroundable", []),
            "documents": [{"file": d["file"], "headings": d.get("headings") or d.get("columns")} for d in inv["documents"]],
            "count": need_oos - have + 1, "avoid": [c["question"] for c in cases if c["type"] == "out_of_scope"],
        }
        try:
            out = llms.factory.chat_json(prompts.messages("eval_out_of_scope", payload), "eval_out_of_scope", temperature=0.5 + 0.2 * attempt, max_tokens=900)
        except LLMError as e:
            rejected.append({"type": "out_of_scope", "reason": f"llm error: {e}"})
            continue
        for item in out.get("questions") or []:
            if sum(c["type"] == "out_of_scope" for c in cases) >= need_oos:
                break
            q = str((item or {}).get("question", "")).strip()
            if not q or _dup(q, cases):
                continue
            ok, why = verify_unanswerable(q)
            if not ok:
                rejected.append({"type": "out_of_scope", "question": q, "reason": f"verifier thinks the documents answer it: {why}"})
                continue
            add({"type": "out_of_scope", "expected_behavior": "refuse", "question": q, "kind": item.get("kind", ""), "why_refuse": item.get("why_refuse", ""), "key_facts": [], "expected_sources": [], "source_chunks": [], "evidence": []})

    # top up until the minimum is met: second questions on already used passages (about a different fact)
    second_pass = [c for c in _candidate_chunks(chunks, random.Random(seed + 2))]
    while len(cases) < MIN_CASES and (pool or second_pass):
        ch = pool.pop(0) if pool else second_pass.pop(0)
        asked = [c["question"] for c in cases if ch.chunk_id in c.get("source_chunks", [])]
        payload = {"agent_scope": scope, "document": ch.doc_id, "passage": ch.text}
        if asked:
            payload["already_asked"] = asked
        try:
            out = llms.factory.chat_json(prompts.messages("eval_answerable", payload), "eval_answerable", temperature=0.3, max_tokens=500)
        except LLMError:
            continue
        q = str(out.get("question", "")).strip()
        facts = [str(f).strip() for f in (out.get("key_facts") or []) if str(f).strip()][:3]
        if out.get("skip") or not q or not facts or any(not fact_present(f, ch.text, 0.8) or len(f.split()) > MAX_FACT_WORDS for f in facts) or _dup(q, cases):
            rejected.append({"type": "answerable", "chunk": ch.chunk_id, "question": q, "reason": "top up candidate failed verification"})
            continue
        add({"type": "answerable", "expected_behavior": "answer", "question": q, "key_facts": facts, "expected_sources": [ch.doc_id], "source_chunks": [ch.chunk_id], "evidence": [ch.text]})

    # dev / holdout split, stratified by type ------------------------------------------------
    by_type: dict[str, list[dict]] = {}
    for c in cases:
        by_type.setdefault(c["type"], []).append(c)
    for group in by_type.values():
        rng.shuffle(group)
        for i, c in enumerate(group):
            c["split"] = "holdout" if i % 3 == 2 else "dev"
    if len(cases) < MIN_CASES:
        log(f"  WARNING: only {len(cases)} verified cases (target {MIN_CASES}); see evalset_rejections.json")
    return cases, rejected
