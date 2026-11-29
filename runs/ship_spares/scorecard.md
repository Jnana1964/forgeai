# Scorecard

| Iteration | Kept | Dev | Holdout | Overall | Fact score | Refusal acc. | Grounded | Failures by category |
|---|---|---|---|---|---|---|---|---|
| 0 | yes | 13/15 (87%) | 6/6 (100%) | 19/21 (90%) | 91% | 100% | 100% | prompt_defect 1, retrieval_miss 1 |
| 1 | reverted | 13/15 (87%) | 6/6 (100%) | 19/21 (90%) | 91% | 100% | 90% | hallucination 1, retrieval_miss 1 |
| 2 | no change | | | | | | | incomplete: groq:qwen/qwen3.8-27b: provider asks to wait 613s (likely daily quota). Message: {"error":{"message":"Rate limit reached for model `qwen/qwen3.8-27b` in organization `org_01ktna15njfx9rabm2f78c4f34` service tier `on_demand` on tokens per day (TPD): Limit 200000, Used 199210, Requested 2207. Please try again in 10m12.144s. Need more tokens? Upgrade to Dev Tier today at https://co |
