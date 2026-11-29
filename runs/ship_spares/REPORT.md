# ForgeAI report: ProcurementAssistant

Run: `runs/ship_spares`  Started: 2026-11-29T20:10:56  Duration: 1.0 min  Mode: unattended

## Verdict

Final agent (definition v0) passes **19 of 21** generated cases (90%): dev 13/15, holdout 6/6.

The holdout cases were never shown to the optimizer, so the holdout score is the better estimate of quality on new questions. No optimizer change was kept, so both numbers measure the generated baseline.

Loop stop reason: stopped by budget or quota during iteration 2: groq:qwen/qwen3.8-27b: provider asks to wait 613s (likely daily quota). Message: {"error":{"message":"Rate limit reached for model `qwen/qwen3.8-27b` in organization `org_01ktna15njfx9rabm2f78c4f34` service tier `on_demand` on tokens per day (TPD): Limit 200000, Used 199210, Requested 2207. Please try again in 10m12.144s. Need more tokens? Upgrade to Dev Tier today at https://co.

## Scorecard per iteration

| Iteration | Kept | Dev | Holdout | Overall | Fact score | Refusal acc. | Grounded | Failures by category |
|---|---|---|---|---|---|---|---|---|
| 0 | yes | 13/15 (87%) | 6/6 (100%) | 19/21 (90%) | 91% | 100% | 100% | prompt_defect 1, retrieval_miss 1 |
| 1 | reverted | 13/15 (87%) | 6/6 (100%) | 19/21 (90%) | 91% | 100% | 90% | hallucination 1, retrieval_miss 1 |
| 2 | no change | | | | | | | incomplete: groq:qwen/qwen3.8-27b: provider asks to wait 613s (likely daily quota). Message: {"error":{"message":"Rate limit reached for model `qwen/qwen3.8-27b` in organization `org_01ktna15njfx9rabm2f78c4f34` service tier `on_demand` on tokens per day (TPD): Limit 200000, Used 199210, Requested 2207. Please try again in 10m12.144s. Need more tokens? Upgrade to Dev Tier today at https://co |

## What still fails and why

* **c11** (ambiguous, dev) _When the spare count dips, how fast should we order more?_ : category **retrieval_miss**, the passages the agent received did not contain the needed facts, so the failure is in retrieval, not in the prompt. Grader: refused an answerable question.
* **c16** (multi_doc, dev) _What is the total cost, including launch delivery fee, for ordering one Mechanical seal (part BP-MS-4101) from supplier S02?_ : category **prompt_defect**, the facts were available but the answer was incomplete, uncited or broke the output contract. Grader: missing key facts (1/2).

1 remaining failure(s) are retrieval misses: BM25 keyword retrieval did not surface the passage. The likely remedy is a hybrid dense retriever, which this build deliberately leaves out to stay offline and deterministic.
Remaining generation failures show the small agent model's limit at following grounding and completeness rules; no learned rule improved the dev score enough to be kept.

## Requirements and groundability

* Scope: The assistant will retrieve spare part information, pricing, and supplier terms from the provided documents, perform calculations for order totals and delivery dates, and indicate approval requirements. It will also handle queries about live stock levels by stating the information is unavailable.
* Audience: Ship technical superintendents responsible for vessel spares procurement.
* Tone: Professional and concise.
* Topic **spare parts lookup by part number or equipment**: supported (verified evidence quote). Evidence (spares_catalogue.csv): "part_no: SF-LB-9901; description: Lifeboat release hook overhaul kit; equipment: Lifeboat davit Fassmer SEL; maker: Fassmer; unit_price_usd:"
* Topic **unit price quotation and order total calculation**: partial (The documents provide unit prices and minimum order quantities but do not describe how to compute the overall order total (e.g., multiplying unit price by ordered quantity, adding taxes, fees, or applying any discounts).). Evidence (spares_catalogue.csv): "unit_price_usd: 980.00; min_order_qty: 1; lead_time_days: 30; supplier_id: S01; criticality: B; hub_stock_singapore_snapshot: 2"
* Topic **expected delivery date based on lead time**: supported (verified evidence quote). Evidence (supplier_terms_S02_asiapac.pdf): "Catalogue lead times are counted in calendar days from the purchase order date."
* Topic **supplier payment, warranty and return terms**: supported (verified evidence quote). Evidence (supplier_terms_S02_asiapac.pdf): "Warranty Parts carry a warranty of 6 months from delivery. 5. Returns Unused parts may be returned within 14 days of delivery, subject to a "
* Topic **purchase approval authority for a given value**: supported (verified evidence quote). Evidence (procurement_policy.pdf): "Orders up to USD 5,000 are approved by the vessel's Technical Superintendent. Orders from USD 5,001 to USD 25,000 require approval by the Te"
* Topic **live stock levels at suppliers' own warehouses**: unsupported (live stock levels at suppliers' own warehouses).
* **Flagged at the requirements stage:** the documents cannot support live stock levels at suppliers' own warehouses. The agent declares these as known gaps and declines them instead of inventing answers; eval cases of type declared_gap test this.

## Agent definition

* Model: `groq:qwen/qwen3.8-27b` at temperature 0.0
* Retrieval: BM25, chunk_size 800, overlap 120, top_k 4, query_expansion False, CSV rows per chunk 3
* Tool **csv_lookup**: Needed to find spare parts and retrieve unit price, lead time, and supplier info from spares_catalogue.csv (evidence: "find spare parts in our catalogue by part number or equipment, quote unit prices and calculate order totals")
* Tool **calculator**: Required to compute order totals (quantity × unit price) and other arithmetic (evidence: "calculate order totals for a given quantity")
* Tool **current_date**: Used to add lead_time_days to today's date to determine expected delivery date (evidence: "tell them the expected delivery date counting from today using the lead time")

Full definition: `agent_definition.json`. Run it with `python -m forgeai chat runs/ship_spares/agent_definition.json`.

## Change log

* Iteration 1 (reverted): retrieval.top_k: 4 -> 10. Why: gold passage ranks (0 based) for 1 retrieval misses: [17]; not in top 30: []. Addressed c11; fixed none.
  Score dev 87% -> 87%, holdout 100% -> 100%. Newly failing: none.
* Iteration 2 (reverted): learned rule for prompt_defect: When answering, explicitly include every numeric fact required by the question (e.g., unit price, fees, totals) and cite the specific passage for each fact; never omit a component that appears in the source documents. Why: The assistant gave an answer but omitted required details from the passages, failing to include all cited facts and to cite them, resulting in an incomplete response. Addressed c16; fixed none.

## Eval set

21 generated cases (ambiguous 3, answerable 10, declared_gap 1, multi_doc 3, out_of_scope 4); 15 dev, 6 holdout. 7 candidate cases were rejected by verification (see `evalset_rejections.json`).

## Judge reliability

* LLM judge calls in the final run: 6 (cases settled by deterministic checks need no judge).
* Fact level disagreements between judge and deterministic matcher: 2 (each re graded with reversed fact order).
* Judge claims overruled because the cited passages support them: 0.
* Agent model `groq:qwen/qwen3.8-27b`, judge model `groq:openai/gpt-oss-20b` (different models, reducing self preference).

## Cost

* Tokens used: 4281 of budget 350000; model calls 102, served from cache 100.
* factory: 0 tokens, 35 calls
* judge: 0 tokens, 20 calls
* agent: 4281 tokens, 47 calls

## Limitations (read before trusting the numbers)

* The eval set is generated by a model from the same documents; it tests what that model thought to ask. Questions that need inference across many passages are under represented.
* Key fact matching is lexical with a verified LLM fallback; a correct answer phrased very differently can still be marked as missing a fact.
* Retrieval is keyword based (BM25); synonyms not in the documents are a known weakness.
* Every file in the folder was read.
