# ForgeAI report: HRPolicyAssistant

Run: `runs/hr_policy`  Started: 2026-11-29T23:09:19  Duration: 0.0 min (report regenerated from cached model responses; the original run's timing is in llm_calls.jsonl of that run)  Mode: unattended

## Verdict

Final agent (definition v2) passes **20 of 21** generated cases (95%): dev 14/15, holdout 6/6.

The holdout cases were never shown to the optimizer, so the holdout score is the better estimate of quality on new questions. Dev and holdout are close, so the kept fixes appear to generalise.

Loop stop reason: no untried fix for the remaining dev failures at iteration 3 (remaining dev failures include suspect eval cases ['c20']).

**Suspected eval defects:** c20. For these the agent's answer is grounded in the documents, but the generated test looks wrong (an expected fact bundling details the question did not ask, or a refusal case the documents actually answer). They still count as failures above. Excluding them the pass rate is 100%. They were deliberately NOT shown to the critic, because tuning the agent to a broken test makes it worse.

## Scorecard per iteration

| Iteration | Kept | Dev | Holdout | Overall | Fact score | Refusal acc. | Grounded | Failures by category |
|---|---|---|---|---|---|---|---|---|
| 0 | yes | 12/15 (80%) | 6/6 (100%) | 18/21 (86%) | 87% | 83% | 100% | prompt_defect 1, retrieval_miss 2 |
| 1 | yes | 13/15 (87%) | 6/6 (100%) | 19/21 (90%) | 93% | 83% | 100% | prompt_defect 1, retrieval_miss 1 |
| 2 | yes | 14/15 (93%) | 6/6 (100%) | 20/21 (95%) | 100% | 83% | 100% | prompt_defect 1 |

## What still fails and why

* **c20** (out_of_scope, dev) _How many days of parental leave am I entitled to as a senior engineer in the Chennai office?_ : category **prompt_defect**, it answered from document content although the question is out of scope. Grader: answered a question it should have refused. **Suspected eval defect:** the answer is fully supported by cited passages, so this refusal case may actually be answerable.

The remaining generation failures are suspected eval defects, so no prompt fix was attempted for them.

## Requirements and groundability

* Scope: The agent answers HR policy questions for shore staff in Mumbai and Chennai offices, covering leave, travel and expense claims, working hours, conduct rules, salary band, and income tax deduction. Answers must cite the specific policy document and heading. If information is not present in the provided documents, the agent informs the user that it is not covered.
* Audience: Shore staff at Meridian Shipmanagement's Mumbai and Chennai offices seeking clear policy guidance.
* Tone: Professional and concise.
* Topic **leave policy for shore staff**: supported (verified evidence quote). Evidence (leave_policy.pdf): "This policy applies to all permanent shore based employees of Meridian Shipmanagement Pvt Ltd in the Mumbai and Chennai offices."
* Topic **travel and expense policy**: supported (verified evidence quote). Evidence (travel_and_expense_policy.pdf): "All business travel must be pre approved by the reporting manager in Compass before tickets are booked through the company travel desk."
* Topic **working hours policy**: supported (verified evidence quote). Evidence (code_of_conduct_and_working_hours.pdf): "Standard office hours are 09:30 to 18:00, Monday to Friday. Core hours, when all staff must be available, are 10:30 to 16:00."
* Topic **code of conduct rules**: supported (verified evidence quote). Evidence (code_of_conduct_and_working_hours.pdf): "Employees may accept gifts or hospitality from suppliers, agents or clients only up to a value of INR 2,000 per occasion."
* Topic **salary band information**: unsupported (The documents do not provide any information about salary bands, such as ranges, grades, or compensation structures.).
* Topic **income tax deduction amount**: unsupported (no passage shares any keyword with the topic).
* Topic **office location applicability (Mumbai vs Chennai)**: supported (verified evidence quote). Evidence (leave_policy.pdf): "This policy applies to all permanent shore based employees of Meridian Shipmanagement Pvt Ltd in the Mumbai and Chennai offices."
* **Flagged at the requirements stage:** the documents cannot support salary band information, income tax deduction amount. The agent declares these as known gaps and declines them instead of inventing answers; eval cases of type declared_gap test this.

## Agent definition

* Model: `groq:openai/gpt-oss-20b` at temperature 0.0
* Retrieval: BM25, chunk_size 800, overlap 120, top_k 9, query_expansion True, CSV rows per chunk 3
* Tools: none attached (the brief only needs answers from the documents)

Full definition: `agent_definition.json`. Run it with `python -m forgeai chat runs/hr_policy/agent_definition.json`.

## Change log

* Iteration 1 (kept): retrieval.top_k: 4 -> 9. Why: gold passage ranks (0 based) for 2 retrieval misses: [8]; not in top 30: ['c10']. Addressed c10, c11; fixed c11.
  Score dev 80% -> 87%, holdout 100% -> 100%. Newly failing: none.
* Iteration 2 (kept): retrieval.query_expansion: False -> True. Why: gold passage ranks (0 based) for 1 retrieval misses: []; not in top 30: ['c10']; vocabulary mismatch suspected, enabling query expansion. Addressed c10; fixed c10.
  Score dev 87% -> 93%, holdout 100% -> 100%. Newly failing: none.

## Eval set

21 generated cases (ambiguous 3, answerable 9, declared_gap 2, multi_doc 3, out_of_scope 4); 15 dev, 6 holdout. 7 candidate cases were rejected by verification (see `evalset_rejections.json`).

## Judge reliability

* LLM judge calls in the final run: 4 (cases settled by deterministic checks need no judge).
* Fact level disagreements between judge and deterministic matcher: 2 (each re graded with reversed fact order).
* Judge claims overruled because the cited passages support them: 0.
* Agent model `groq:openai/gpt-oss-20b`, judge model `groq:openai/gpt-oss-120b` (different models, reducing self preference).

## Cost

* Tokens used: 0 of budget 350000; model calls 134, served from cache 134.
* factory: 0 tokens, 33 calls
* judge: 0 tokens, 17 calls
* agent: 0 tokens, 84 calls

## Limitations (read before trusting the numbers)

* The eval set is generated by a model from the same documents; it tests what that model thought to ask. Questions that need inference across many passages are under represented.
* Key fact matching is lexical with a verified LLM fallback; a correct answer phrased very differently can still be marked as missing a fact.
* Retrieval is keyword based (BM25); synonyms not in the documents are a known weakness.
* Every file in the folder was read.
