"""The generic runtime that executes ANY agent definition ForgeAI produces.

The same code path is used by the eval harness and by the chat runner, so what is tested is what ships.
Flow per question: retrieve passages -> model answers in the output contract (or asks for tools) ->
tools run -> model answers -> deterministic contract validation.
"""
from __future__ import annotations

import json
from pathlib import Path

from .documents import chunk_documents, load_folder
from .llm import LLM, LLMFormatError
from .retrieval import BM25Index
from .textutil import looks_like_refusal
from .tools import REGISTRY, run_tool

CONTRACT_TEXT = """OUTPUT FORMAT (mandatory)
Reply with ONE JSON object and nothing else:
{
 "answer": "your answer to the user, plain text",
 "citations": ["S1"],
 "refused": false,
 "refusal_reason": null,
 "confidence": "high"
}
* citations: ids of the passages (S1, S2, ...) that support the answer. Never cite an id you were not given.
* refused: true when you decline (out of scope, must refuse topic, or the passages do not contain the answer). Then citations is [] and refusal_reason is one of "out_of_scope", "not_in_documents", "restricted_topic".
* confidence: "high", "medium" or "low"."""

TOOL_CONTRACT_TEXT = """
TOOLS
You may call the tools listed in the input under "tools_available". To call tools, reply with:
{"tool_calls": [{"tool": "tool_name", "args": {...}}]}
and nothing else. You will receive the results under "tool_results" and must then reply with the normal output format. When an answer uses a tool result, add "tool:<tool_name>" to citations. Never invent tool results."""


def compose_system_prompt(defn: dict) -> str:
    parts = [defn["system_prompt"].strip()]
    rules = defn.get("learned_rules") or []
    if rules:
        parts.append("RULES LEARNED FROM EVALUATION\n" + "\n".join(f"* {r['rule']}" for r in rules))
    parts.append(CONTRACT_TEXT)
    if defn.get("tools"):
        parts.append(TOOL_CONTRACT_TEXT.strip())
    return "\n\n".join(parts)


class Agent:
    def __init__(self, definition: dict, base_dir: str | Path, llm: LLM):
        self.defn = definition
        self.base_dir = Path(base_dir)
        self.llm = llm
        r = definition["retrieval"]
        doc_dir = self.base_dir / r.get("documents_dir", "documents")
        self.docs, self.skipped = load_folder(doc_dir)
        self.chunks = chunk_documents(self.docs, r["chunk_size"], r["chunk_overlap"], r.get("csv_rows_per_chunk", 5))
        self.index = BM25Index(self.chunks)
        self.tool_names = [t["name"] for t in definition.get("tools", []) if t["name"] in REGISTRY]
        self.tool_ctx = {"csv_tables": {d.doc_id: {"header": d.csv_header, "rows": d.csv_rows} for d in self.docs if d.kind == "csv"}}
        self.system_prompt = compose_system_prompt(definition)

    @classmethod
    def from_file(cls, path: str | Path, llm: LLM) -> "Agent":
        path = Path(path)
        return cls(json.loads(path.read_text(encoding="utf-8")), path.parent, llm)

    # retrieval -----------------------------------------------------------------------
    def retrieve(self, question: str) -> list:
        r = self.defn["retrieval"]
        k = int(r["top_k"])
        if r.get("query_expansion"):
            from . import prompts

            try:
                out = self.llm.chat_json(prompts.messages("query_expansion", {"question": question}), "query_expansion", max_tokens=300)
                qs = [question] + [q for q in out.get("queries", []) if isinstance(q, str)][:2]
            except Exception:
                qs = [question]
            return self.index.multi_search(qs, k)
        return self.index.search(question, k)

    # answering -----------------------------------------------------------------------
    def ask(self, question: str, history: list[dict] | None = None) -> dict:
        hits = self.retrieve(question if not history else question + " " + " ".join(h["content"] for h in history[-2:] if h["role"] == "user"))
        passages = [{"id": f"S{i + 1}", "source": c.doc_id, "page": c.page, "text": c.text} for i, (c, _) in enumerate(hits)]
        payload = {"question": question, "passages": passages}
        if history:
            payload["conversation_so_far"] = history[-4:]
        if self.tool_names:
            payload["tools_available"] = [REGISTRY[n].spec() for n in self.tool_names]
        tool_trace: list[dict] = []
        errors: list[str] = []
        obj: dict = {}
        temp = float(self.defn.get("model", {}).get("temperature", 0.0))
        max_tokens = int(self.defn.get("model", {}).get("max_tokens", 900))
        for round_no in range(3):
            if tool_trace:
                payload["tool_results"] = tool_trace
            msgs = [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": "INPUT:\n```json\n" + json.dumps(payload, ensure_ascii=False, indent=1) + "\n```\nReply with the JSON object only."},
            ]
            try:
                obj = self.llm.chat_json(msgs, "agent_answer", temperature=temp, max_tokens=max_tokens)
            except LLMFormatError:
                errors.append("invalid_json")
                obj = {"answer": "", "citations": [], "refused": False}
                break
            if not isinstance(obj, dict):
                errors.append("invalid_json")
                obj = {"answer": str(obj), "citations": [], "refused": False}
                break
            calls = obj.get("tool_calls")
            if calls and not str(obj.get("answer") or "").strip():
                if round_no == 2 or not self.tool_names:
                    errors.append("tool_loop" if self.tool_names else "tool_call_without_tools")
                    break
                for call in calls[:3] if isinstance(calls, list) else []:
                    name = (call or {}).get("tool")
                    if name not in self.tool_names:
                        tool_trace.append({"tool": name, "args": call.get("args"), "result": {"error": "tool not attached to this agent"}})
                        errors.append("unattached_tool_call")
                        continue
                    tool_trace.append({"tool": name, "args": call.get("args", {}), "result": run_tool(name, call.get("args", {}), self.tool_ctx)})
                continue
            break
        return self._validate(question, obj, passages, hits, tool_trace, errors)

    def _validate(self, question, obj, passages, hits, tool_trace, errors) -> dict:
        answer = obj.get("answer")
        if not isinstance(answer, str):
            errors.append("answer_not_string")
            answer = json.dumps(answer) if answer is not None else ""
        refused = obj.get("refused")
        if not isinstance(refused, bool):
            errors.append("refused_not_boolean")
            refused = looks_like_refusal(answer)
        ids = {p["id"]: p for p in passages}
        used_tools = {t["tool"] for t in tool_trace if "error" not in (t.get("result") or {})}
        cites, bad = [], []
        for c in obj.get("citations") or []:
            c = str(c).strip()
            if c in ids:
                cites.append(c)
            elif c.startswith("tool:") and c[5:] in used_tools:
                cites.append(c)
            else:
                bad.append(c)
        if bad:
            errors.append("invented_citation:" + ",".join(bad))
        if not refused and looks_like_refusal(answer) and not cites:
            refused = True
            errors.append("implicit_refusal")
        if not refused and not cites and answer.strip():
            errors.append("uncited_answer")
        if refused and cites:
            cites = []
        return {
            "question": question,
            "answer": answer,
            "refused": refused,
            "refusal_reason": obj.get("refusal_reason"),
            "confidence": obj.get("confidence"),
            "citations": cites,
            "cited_sources": sorted({ids[c]["source"] for c in cites if c in ids}),
            "retrieved": [{"id": p["id"], "chunk_id": h[0].chunk_id, "source": p["source"], "page": p["page"], "score": round(h[1], 3)} for p, h in zip(passages, hits)],
            "passages": passages,
            "tool_trace": tool_trace,
            "contract_errors": errors,
        }
