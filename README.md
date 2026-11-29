<div align="center">

# 🏭 ForgeAI

### An Agent Factory That Distrusts Itself

Brief → Interview → Ground → Generate → Test → Judge → **Fix** → Report

<img src="https://img.shields.io/static/v1?style=flat&label=status&message=demos%20committed&color=2ea44f" alt="status demos committed"> <img src="https://img.shields.io/static/v1?style=flat&label=Python&message=3.12&color=3776AB&logo=python&logoColor=white" alt="Python 3.12"> <img src="https://img.shields.io/static/v1?style=flat&label=Groq&message=free%20tier&color=F55036" alt="Groq free tier"> <img src="https://img.shields.io/static/v1?style=flat&label=models&message=gpt-oss%20%C2%B7%20qwen&color=6f42c1" alt="models gpt-oss · qwen"> <img src="https://img.shields.io/static/v1?style=flat&label=Streamlit&message=UI&color=FF4B4B&logo=streamlit&logoColor=white" alt="Streamlit UI">
<br>
<img src="https://img.shields.io/static/v1?style=flat&label=tests&message=16%20passing&color=2ea44f" alt="tests 16 passing"> <img src="https://img.shields.io/static/v1?style=flat&label=runs%20offline&message=mock%2C%20no%20API%20key&color=0e8a8a" alt="runs offline mock, no API key"> <img src="https://img.shields.io/static/v1?style=flat&label=retrieval&message=BM25&color=555555" alt="retrieval BM25"> <img src="https://img.shields.io/static/v1?style=flat&label=HR%20demo&message=95%25&color=1f6feb" alt="HR demo 95%"> <img src="https://img.shields.io/static/v1?style=flat&label=spares%20demo&message=90%25&color=1f6feb" alt="spares demo 90%">

**Generates the agent. Tests it like a QA engineer. Reports what still fails.**

🚀 [Live app](https://forgeai-jnana.streamlit.app) · 🌐 [Live run reports](https://forgeai-omega-one.vercel.app) · 🎬 [Demo video](https://youtu.be/jCs2fepKXSs) · 📊 [HR run report](runs/hr_policy/REPORT.md) · 📦 [Spares run report](runs/ship_spares/REPORT.md) · 📘 [How it works](#how-the-nine-requirements-are-met)

_A factory that claims 100% is suspicious. This one explains its 95%._

</div>

---

## 🌐 Hosted app

* Live app: https://forgeai-jnana.streamlit.app
* Run reports: https://forgeai-omega-one.vercel.app

## 🏭 What it is

ForgeAI takes a one paragraph brief and a folder of documents and turns them into a working, tested question answering agent without anyone in the loop. It interviews the requester, writes the requirements, checks that the documents can actually support them, generates the agent (system prompt, retrieval settings, tools, output contract), writes its own test set, grades the agent, diagnoses the failures and applies targeted fixes for up to three iterations. At the end it hands back the agent definition, a scorecard per iteration and a report that says plainly what still fails and why.

Every stage runs on small open models on the Groq free tier. Those models make mistakes, so the central design rule of ForgeAI is simple: **never take a model's word for a fact when code can check it.** Evidence quotes, key facts, judge verdicts and tool justifications are all verified deterministically before the factory acts on them.

## 📊 Results of the two committed demo runs

| Demo | Documents | Tools attached | Flagged as not supported by the documents | Final score | Dev | Holdout |
|---|---|---|---|---|---|---|
| HR policy assistant (`runs/hr_policy`) | 3 policy PDFs | none | salary bands, income tax deduction | 20/21 (95%) | 80% → 87% → 93% | 6/6 |
| Ship spares procurement assistant (`runs/ship_spares`) | catalogue CSV + 3 PDFs | csv_lookup, calculator, current_date | live stock at suppliers' own warehouses | 19/21 (90%) | 87% | 6/6 |

* **HR:** the optimizer kept two fixes. It raised top_k after measuring that the right passage was ranked 9th, then switched on query expansion for a vocabulary mismatch. Holdout never dropped. The one remaining failure (c20) was flagged by the factory as a suspected broken test: the "out of scope" question about parental leave is in fact answerable from the leave policy, and it was deliberately kept away from the critic.
* **Ship spares:** a retrieval change that did not help was reverted. The run then stopped cleanly when the agent model's free daily token quota ran out, and the report records that instead of pretending the loop finished. The remaining failures are one keyword retrieval miss ("spare count dips" versus "falls below 2") and one answer that gave a correct total but left out the unit price.

Neither demo agent got a weather tool. Each full run, with every artifact, is committed under `runs/`.

## Quick start (Windows, PowerShell)

```powershell
git clone https://github.com/Jnana1964/forgeai.git
cd forgeai
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env        # then put your GROQ_API_KEY in .env
python -m forgeai check       # all three models must answer OK
python -m pytest -q           # 16 offline tests, no API key needed
```

Run the factory on any brief and folder:

```powershell
python -m forgeai build --brief path\to\brief.txt --docs path\to\folder --out runs\my_agent
python -m forgeai chat runs\my_agent\agent_definition.json
```

Options for `build`:

* `--interactive` asks the clarifying questions in the terminal. Without it the run is unattended, and the conservative default answers are recorded as assumptions.
* `--review` pauses so a human can approve or edit the requirements before generation.
* `--tournament` lets the dev eval set choose between two generated system prompts.
* `--budget N` caps the tokens for the whole run.
* `--agent-model` and `--judge-model` override the model for a role.

`chat` also takes `--agent-model`, so any generated definition can run on a different model (useful when one model's daily quota is used up). Web UI: `streamlit run app.py` (run the factory, chat with any generated agent, browse run artifacts). Offline smoke run with no key: add `--mock` to any command. The mock is a heuristic stand in for tests, and its scores mean nothing.

## How the nine requirements are met

| # | Requirement | Where | How |
|---|---|---|---|
| 1 | Intake interviewer | `forgeai/intake.py`, `prompts/intake_questions.md`, `prompts/requirements.md` | Reads the brief plus an inventory of the folder, asks at most 5 questions (terminal dialogue with `--interactive`, recorded defaults when unattended), and writes `03_requirements.json` and `requirements.md`: scope, audience, tone, must answer and must refuse topics, assumptions. Topics keep the brief's qualifiers (whose data, which place, live or fixed). |
| 2 | Groundability guard | `forgeai/guard.py`, `prompts/groundability.md` | Every must answer topic is retrieved against the documents and judged. A "supported" verdict needs an evidence quote that string matching finds in the passages; a topic with zero keyword overlap is unsupported without asking a model; live versus snapshot and different party or place count as unsupported. Unsupported topics are flagged in the requirements, written into the agent as declared gaps it must decline, and tested by `declared_gap` eval cases. If nothing is supported the factory stops instead of producing an agent. |
| 3 | Agent generator | `forgeai/generator.py` | The model writes only the role specific prose. The factory writes the grounding, refusal, citation and tool rules itself, so a weak model cannot drop them. Retrieval starts from document statistics. A tool is attached only if its evidence is found in the brief, the evidence expresses a need for that tool, its precondition holds (CSV lookup needs a CSV) and it does not only serve an unsupported topic. The output contract is a JSON schema checked at runtime. |
| 4 | Eval generator | `forgeai/evalgen.py`, `prompts/eval_*.md` | 20+ cases generated from the documents: answerable (source document plus atomic key facts), ambiguous rewrites, multi document, out of scope and declared gaps. Every key fact is string verified against its source passage and must be atomic; every refusal case is confirmed unanswerable by a second model; rejected candidates are logged in `evalset_rejections.json`. The set is split into dev and holdout. |
| 5 | Judge | `forgeai/judge.py`, `prompts/judge.md` | Deterministic fact, citation and contract checks first; the LLM judge only where they are inconclusive. Defences: a judge from a different model family than the agent (self preference), per fact grading with quotes verified in the answer (verbosity), pointwise scoring plus a reversed order regrade on disagreement (position bias), and overruling judge claims that the passages clearly support. The judge sees tool results as evidence. |
| 6 | Critic and optimizer loop | `forgeai/optimizer.py`, `prompts/critic.md` | Every dev failure is classified as retrieval miss, wrong refusal, hallucination or prompt defect. Each iteration applies one targeted fix to the largest category: retrieval parameters from the measured rank of the right passage, or one general rule from the critic (rejected if it copies eval wording or contains numbers). A change that does not improve dev is reverted; the loop stops after two non improving iterations, at three iterations, or on budget. Every change is logged with its reason, the cases it addressed, the cases it fixed and the score before and after. |
| 7 | Honest reporting | `forgeai/report.py` | `REPORT.md` with the per iteration scorecard, dev versus holdout (holdout is never shown to the optimizer), every remaining failure with its category and reason, suspected eval defects with a score that excludes them, judge reliability numbers, token cost and limitations. |
| 8 | Runnable product | `forgeai/agent_runtime.py`, `forgeai/chat.py`, `app.py` | One generic runtime loads any `agent_definition.json`; the eval harness and the chat runner use the same code path, so what is tested is what ships. |
| 9 | Two demonstrations | `demos/`, `runs/` | Two deliberately different briefs and document sets (see Results above), with requirements, definitions per iteration, eval sets, iteration logs, scorecards, reports and model call logs committed. Synthesis prompts for the documents are in `demos/SYNTHESIS_PROMPTS.md`. |

## Pipeline

```
brief + folder
  → inventory (files, headings, CSV columns; unreadable files flagged)
  → intake interview (at most 5 questions) → requirements
  → groundability guard (verified evidence per topic) → declared gaps
  → [optional human checkpoint]
  → tool selection (verified) + system prompt + retrieval config + output contract = agent_definition.v0.json
  → eval generation (verified, dev and holdout split)
  → run evals → judge → classify failures → one targeted fix → re run   (max 3 iterations, revert on no gain)
  → agent_definition.json + scorecard + REPORT.md
```

## How the factory distrusts itself

* **Models never get the last word on facts.** Evidence quotes, key facts, judge quotes and tool justifications are verified by string matching (`forgeai/textutil.py`).
* **Safety critical prompt rules are written by code,** not by a model.
* **The tests are tested.** A refusal case survives only if a second model agrees it cannot be answered, and key facts must be atomic and present in their source passage.
* **Broken tests are flagged, not fixed for.** When an agent answer is fully grounded but the test looks wrong (a refusal case the documents answer, or an expected fact that bundles details the question never asked), the case is marked as a suspected eval defect. It still counts as a failure, but the critic never sees it, because tuning an agent to a broken test makes it worse.
* **The optimizer sees only dev failures;** holdout measures whether fixes generalise.
* **Learned rules that copy eval wording are rejected,** so the optimizer cannot overfit to its own tests.
* **A fix that does not improve the dev score is reverted,** and the loop stops when fixes stop paying for themselves.
* **A rejected or revoked API key stops the run immediately,** so no report is ever built on failed calls.

## Bugs my own pipeline caught during development

Reading the failures, rather than trusting the scores, exposed these. Each one is fixed and covered by a test.

1. **Broken test cases.** In the first HR run, three of five failures were wrong tests, not wrong answers: an expected fact bundled a probation notice period the question never asked about, and an "out of scope" question was answerable. The critic was learning a harmful rule from them. Fix: atomic key facts, plus suspected eval defect detection that keeps such cases away from the critic.
2. **A judge blind to tools.** The judge marked a correct calculator answer (1325 + 150 = 1475) as a hallucination because it never saw tool results. Fix: tool results are passed to the judge as evidence.
3. **A dead key scored as agent failures.** When the API key was revoked mid run, failed calls were being scored as agent mistakes. Fix: authentication errors are fatal, and any other failed call gets its own category that never reaches the critic.
4. **A provider quirk.** On gpt-oss, Groq sometimes rejects the agent's JSON as a native tool call. Fix: the client recovers the intended JSON from the provider's error instead of failing.
5. **A guard fooled by keywords.** "Live stock at suppliers' warehouses" was first accepted because the catalogue has a hub stock snapshot column. Fix: requirements keep the brief's qualifiers and the guard checks them.

## Models and free tier quotas

Groq retired its Llama models and older Qwen models in 2026. The three text models left on the free tier are used one per role, so the work spreads across three separate daily quotas (about 200K tokens per model per day):

| Role | Default |
|---|---|
| Factory (intake, generation, eval writing, critic) | `groq:openai/gpt-oss-120b` |
| Agent (the generated agent) | `groq:openai/gpt-oss-20b` |
| Judge | `groq:qwen/qwen3.8-27b` (a different family from the agent) |

The ship spares demo ran the agent on `qwen/qwen3.8-27b` and the judge on `gpt-oss-20b` (see `scripts/run_demos.ps1`), so in both demos the judge never grades its own model family. The client paces requests to stay within tokens per minute, honours retry hints, and caches every response on disk (`.forgeai_cache/`), so an interrupted run restarts with the same command and finished calls cost nothing. Any OpenAI compatible endpoint works: `ollama:` for a free local model, or `openai_compat:` for another hosted provider.

## Run artifacts

Each run folder is self contained and reproducible: `01_inventory.json`, `02_intake.json`, `03_requirements.json`, `requirements.md`, `04_groundability.json`, `05_tool_selection.json`, `agent_definition.v0.json`, `06_evalset.json`, `evalset_rejections.json`, `iterations/iter_N/`, `07_iteration_log.json`, `08_scorecard.json`, `scorecard.md`, `final_results.json`, `agent_definition.json`, `REPORT.md`, `llm_calls.jsonl`, plus copies of the input brief and documents.

## Stretch goals implemented

* **Prompt tournament** (`--tournament`): two prompt styles; the dev set picks the winner using pointwise scores, and the comparison goes in the report.
* **Budget enforcement:** a token budget per run, early stop after two non improving iterations, and a clean stop with a report when a quota runs out (visible in the ship spares run).
* **Human checkpoint** (`--review`): approve or edit the requirements before generation; the guard re runs on edits.
* **Regression mode:** `python -m forgeai regress --old runs/hr_policy --docs new_folder --out runs/hr_policy_v2` re runs the old eval set against an agent regenerated from the same requirements and reports what broke, what was fixed and which cases went stale because the documents changed.
* **Streamlit UI** for the factory and the chat runner (`app.py`), run locally.
* **Hosted run reports:** [forgeai-omega-one.vercel.app](https://forgeai-omega-one.vercel.app) is a static export of the committed runs (`python scripts/export_static.py`). It needs no server and no API key, so it never sleeps and cannot spend anyone's model quota. Chatting with an agent or running the factory calls a model, so those run locally.

## Limitations

* Retrieval is BM25 (keyword). It is deterministic, offline and explainable, but it misses synonyms the documents never use. Query expansion is the optimizer's fallback; a hybrid dense retriever is the natural next step.
* The eval set is written by a model and may be easier than real user traffic.
* Lexical fact matching can miss a correct answer that is heavily reworded; the verified LLM judge is the fallback.
* Scanned PDFs without a text layer are detected and reported, not OCRed.
* Free tier quotas limit how many full runs fit in a day; the cache and the budget stop keep runs honest when a quota ends.

## Repository layout

```
forgeai/        package: config, llm client, documents, retrieval, tools, intake, guard, generator,
                evalgen, judge, optimizer, report, factory, agent_runtime, chat, regress, mock_llm
prompts/        every model instruction, committed (eval generation prompts included)
demos/          two briefs, their documents, the synthesis prompts and the script that writes them
runs/           committed artifacts of the two demo runs
scripts/        commands that reproduce both demo runs
tests/          offline tests: deterministic checks, HTTP client failure handling, full mock pipeline runs
app.py          Streamlit UI
```

---

<div align="center">

**Bollu Jnana Keerthana** · [jnanabollu@gmail.com](mailto:jnanabollu@gmail.com) · [github.com/Jnana1964](https://github.com/Jnana1964)

</div>
