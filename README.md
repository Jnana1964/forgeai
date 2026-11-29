# ForgeAI: the agent that builds agents

ForgeAI takes a one paragraph brief and a folder of documents and, unattended, produces a working and tested question answering agent: requirements, system prompt, retrieval configuration, tool selection, output contract and a generated evaluation set. It then runs a critic and optimizer loop (at most 3 iterations) and hands back the final agent definition, a per iteration scorecard and a report that says what still fails and why.

Every stage runs on small open models through the Groq free tier. Because those models are unreliable, the factory checks its own output with deterministic tests at every step instead of trusting it.

## Quick start (Windows, PowerShell)

```powershell
git clone https://github.com/Jnana1964/forgeai.git
cd forgeai
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env        # then put your GROQ_API_KEY in .env
python -m forgeai check       # confirms all three models answer
python -m pytest -q           # offline tests, no API key needed
```

Run the factory on any brief and folder:

```powershell
python -m forgeai build --brief path\to\brief.txt --docs path\to\folder --out runs\my_agent
python -m forgeai chat runs\my_agent\agent_definition.json
```

Useful options for `build`: `--interactive` asks the clarifying questions in the terminal (by default the run is unattended and the defaults are recorded as assumptions); `--review` pauses for a human to approve or edit the requirements; `--tournament` lets the eval set pick between two generated system prompts; `--budget N` caps tokens for the run.

Web UI: `streamlit run app.py` (factory, chat with any generated agent, browse run artifacts).

Offline smoke run without any key: add `--mock` to any command. The mock is a heuristic stand in used for tests; its scores mean nothing.

## How the nine requirements are met

| # | Requirement | Where | How |
|---|---|---|---|
| 1 | Intake interviewer | `forgeai/intake.py`, `prompts/intake_questions.md`, `prompts/requirements.md` | Reads brief plus a document inventory, asks at most 5 questions (CLI dialogue with `--interactive`, conservative defaults when unattended), writes `03_requirements.json` and `requirements.md` with scope, audience, tone, must answer and must refuse topics, assumptions. |
| 2 | Groundability guard | `forgeai/guard.py` | Each must answer topic is retrieved against the documents and judged. A "supported" verdict needs an evidence quote that string matching finds in the passages; zero keyword overlap is unsupported without asking a model. Unsupported topics are flagged in the requirements, written into the agent as declared gaps it must decline, and tested by `declared_gap` eval cases. If nothing is supported the factory stops instead of generating an agent. |
| 3 | Agent generator | `forgeai/generator.py` | Model writes the role specific prose; the factory itself writes the non negotiable grounding, refusal, citation and tool rules so a weak model cannot drop them. Retrieval starts from document statistics. Tools: the model proposes, then a tool is attached only if its evidence quote is found in the brief or requirements, the quote expresses a need for that tool, its precondition holds (CSV lookup needs a CSV) and it does not only serve an unsupported topic. Output contract is a JSON schema checked at runtime. |
| 4 | Eval generator | `forgeai/evalgen.py`, `prompts/eval_*.md` | 20+ cases generated from the documents: answerable (source document plus key facts), ambiguous rewrites, multi document, out of scope, declared gaps. Every key fact is string verified against its source passage; every refusal case is verified unanswerable by a second model; rejected candidates are logged in `evalset_rejections.json`. Cases are split into dev and holdout. |
| 5 | Judge | `forgeai/judge.py` | Deterministic fact matching, citation and contract checks first; the LLM judge only where they are inconclusive. Defences: different model family than the agent (self preference), per fact grading with verified quotes (verbosity), pointwise scoring plus a reversed order regrade on disagreement (position bias), and overruling judge claims the passages clearly support (judge hallucination). |
| 6 | Critic and optimizer loop | `forgeai/optimizer.py`, `prompts/critic.md` | Every dev failure is classified as retrieval miss, wrong refusal, hallucination or prompt defect. One targeted fix per category: retrieval parameters from the measured rank of the gold passage, or one general learned rule from the critic (rejected if it copies eval wording or contains numbers). Max 3 iterations; a change that lowers the dev score is reverted and the loop stops. Every change is logged with reason, cases addressed, cases fixed, score before and after. |
| 7 | Honest reporting | `forgeai/report.py` | `REPORT.md` with the scorecard per iteration, dev versus holdout (holdout is never shown to the optimizer), every remaining failure with its category and reason, judge reliability numbers, token cost, and limitations. |
| 8 | Runnable product | `forgeai/agent_runtime.py`, `forgeai/chat.py`, `app.py` | One generic runtime loads any produced `agent_definition.json`; the same code path is used by the eval harness and the chat runner. |
| 9 | Two demonstrations | `demos/`, `runs/` | HR policy assistant over 3 PDFs (no tools needed), ship spares procurement assistant over a CSV catalogue and 3 PDFs (lookup, calculator and date tools needed). Full artifacts of both runs are committed under `runs/`. |

## Pipeline

```
brief + folder
  → inventory (files, headings, CSV columns, unreadable files flagged)
  → intake interview (max 5 questions) → requirements
  → groundability guard (verified evidence per topic) → declared gaps
  → [optional human checkpoint]
  → tool selection (verified) + system prompt + retrieval config + output contract = agent_definition.v0.json
  → eval generation (verified, dev/holdout split)
  → run evals → judge → classify failures → targeted fix → re run   (at most 3 times, revert on regression)
  → agent_definition.json + scorecard + REPORT.md
```

## How the factory distrusts itself

* Models never get the last word on facts: evidence quotes, key facts, judge quotes and tool justifications are all verified by string matching (`forgeai/textutil.py`).
* Safety critical prompt rules are written by code, not by a model.
* The eval set is filtered: a refusal case survives only if a second model, looking at the best retrieved passages, agrees it cannot be answered.
* The optimizer sees only dev failures; holdout cases measure whether fixes generalise.
* Learned rules that copy eval wording are rejected, to stop the optimizer from overfitting to its own tests.
* A fix that lowers the dev score is reverted; the loop stops when an iteration does not pay for itself.

## Models and free tier quotas

Defaults (one model per role, each with its own Groq free daily quota of about 200K tokens):

| Role | Default |
|---|---|
| Factory (intake, generation, eval writing, critic) | `groq:openai/gpt-oss-120b` |
| Agent (the generated agent) | `groq:openai/gpt-oss-20b` |
| Judge | `groq:qwen/qwen3.8-27b` (different family from the agent) |

The client paces requests against tokens per minute, honours retry hints, and caches every response on disk (`.forgeai_cache/`), so an interrupted run can be restarted with the same command and completed calls cost nothing. Any OpenAI compatible endpoint works: `ollama:` for a free local model, or `cerebras:` / `openai_compat:` for other hosted providers. A 401 or 403 from a provider stops the run immediately, so no report is ever built on failed calls.

## Run artifacts

Each run folder contains `01_inventory.json`, `02_intake.json`, `03_requirements.json`, `requirements.md`, `04_groundability.json`, `05_tool_selection.json`, `agent_definition.v0.json`, `06_evalset.json`, `evalset_rejections.json`, `iterations/iter_N/`, `07_iteration_log.json`, `08_scorecard.json`, `scorecard.md`, `final_results.json`, `agent_definition.json`, `REPORT.md`, `llm_calls.jsonl` and copies of the input brief and documents, so every run is self contained and reproducible.

## Stretch goals implemented

* Prompt tournament (`--tournament`): two prompt styles, the dev set picks the winner with pointwise scores; comparison in the report.
* Budget enforcement: token budget per run, early stop when an iteration does not improve, clean stop with a report on quota exhaustion.
* Human checkpoint (`--review`): approve or edit the requirements before generation; the guard re runs on edits.
* Regression mode: `python -m forgeai regress --old runs/hr_policy --docs new_folder --out runs/hr_policy_v2` re runs the old eval set against an agent regenerated from the same requirements and reports what broke, what was fixed and which cases went stale because the documents changed.
* Streamlit UI for the factory and the chat runner (`app.py`).

## Limitations

* Retrieval is BM25 (keyword). It is deterministic, offline and explainable, but misses synonyms the documents never use; query expansion is the optimizer's fallback.
* The eval set is generated by a model and may be easier than real user traffic.
* Lexical fact matching can miss a correct but heavily reworded answer; the verified LLM judge is the fallback.
* Scanned PDFs without a text layer are detected and reported, not OCRed.

## Repository layout

```
forgeai/        package: config, llm client, documents, retrieval, tools, intake, guard, generator,
                evalgen, judge, optimizer, report, factory, agent_runtime, chat, regress, mock_llm
prompts/        every model instruction, committed (eval generation prompts included)
demos/          two briefs, their documents, the synthesis prompts and the script that writes them
runs/           committed artifacts of the two demo runs
tests/          offline tests (deterministic checks and a full mock pipeline run)
app.py          Streamlit UI
```
