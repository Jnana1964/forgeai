"""Command line interface.

  python -m forgeai build  --brief BRIEF.txt --docs FOLDER --out runs/NAME [--interactive] [--review] [--tournament]
  python -m forgeai chat   runs/NAME/agent_definition.json [--question "..."]
  python -m forgeai eval   runs/NAME/agent_definition.json --evalset runs/NAME/06_evalset.json
  python -m forgeai regress --old runs/NAME --docs NEW_FOLDER --out runs/NAME_v2
  python -m forgeai check   (verifies API keys and models respond)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from .config import Settings


def _settings(args) -> Settings:
    s = Settings().with_overrides(
        factory_model=getattr(args, "factory_model", None), agent_model=getattr(args, "agent_model", None),
        judge_model=getattr(args, "judge_model", None), token_budget=getattr(args, "budget", None),
    )
    if getattr(args, "mock", False):
        s = s.use_mock()
    if getattr(args, "no_cache", False):
        s = s.with_overrides(cache_enabled=False)
    return s


def _cli_ask(q: dict) -> str:
    print(f"\n  Q{q['n']}/{q['total']}: {q['question']}")
    if q.get("why"):
        print(f"     (why: {q['why']})")
    print(f"     default if you press Enter: {q['default']}")
    try:
        return input("  your answer> ")
    except EOFError:
        return ""


def _cli_approve(md_path: Path) -> bool:
    print("\n" + md_path.read_text(encoding="utf-8"))
    req_json = md_path.parent / "03_requirements.json"
    print(f"Human checkpoint. To edit, change {req_json} now (lists like must_answer_topics), save, then come back.")
    while True:
        try:
            a = input("Approve requirements? [y]es / [n]o (abort) / [o]pen file in editor: ").strip().lower()
        except EOFError:
            return True
        if a in ("", "y", "yes"):
            return True
        if a in ("n", "no"):
            return False
        if a in ("o", "open"):
            if os.name == "nt":
                subprocess.call(["notepad", str(req_json)])
            else:
                subprocess.call([os.environ.get("EDITOR", "nano"), str(req_json)])


def cmd_build(args) -> int:
    from .factory import FactoryBlocked, run_factory
    from .llm import AuthError, BudgetExceeded, LLMError, QuotaExhausted

    brief = Path(args.brief).read_text(encoding="utf-8") if Path(args.brief).exists() else args.brief
    try:
        run_factory(
            brief, args.docs, args.out, _settings(args),
            ask=_cli_ask if args.interactive else None,
            approve=_cli_approve if args.review else None,
            tournament=args.tournament, seed=args.seed,
        )
    except FactoryBlocked as e:
        print(f"\nFACTORY STOPPED: {e}")
        return 2
    except (BudgetExceeded, QuotaExhausted) as e:
        print(f"\nOUT OF BUDGET OR QUOTA: {e}\nRe-run the same command later: finished model calls are cached and will not be repeated.")
        return 3
    except AuthError as e:
        print(f"\nAPI KEY PROBLEM, RUN STOPPED: {e}")
        return 5
    except LLMError as e:
        print(f"\nMODEL ERROR: {e}")
        return 4
    return 0


def cmd_chat(args) -> int:
    from .chat import repl

    repl(args.definition, _settings(args), args.question, model_override=args.agent_model)
    return 0


def cmd_eval(args) -> int:
    from .llm import LLMSet
    from .optimizer import run_eval, score

    path = Path(args.definition)
    defn = json.loads(path.read_text(encoding="utf-8"))
    cases = json.loads(Path(args.evalset).read_text(encoding="utf-8"))["cases"]
    llms = LLMSet(_settings(args))
    res = run_eval(defn, path.parent, cases, llms)
    print(json.dumps(score(res), indent=2))
    return 0


def cmd_regress(args) -> int:
    from .regress import run_regression

    run_regression(args.old, args.docs, args.out, _settings(args))
    return 0


def cmd_check(args) -> int:
    from .llm import LLMSet

    s = _settings(args)
    llms = LLMSet(s.with_overrides(cache_enabled=False))
    ok = True
    for role in ("factory", "agent", "judge"):
        llm = getattr(llms, role)
        try:
            out = llm.chat_json([{"role": "user", "content": 'Reply with the JSON {"ok": true}.'}], "check", max_tokens=200)
            print(f"{role:<8} {llm.name:<40} OK {out}")
        except Exception as e:
            ok = False
            print(f"{role:<8} {llm.name:<40} FAILED: {e}")
    return 0 if ok else 1


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="forgeai", description="ForgeAI: the agent that builds agents")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--factory-model", help="provider:model for intake, generation, eval writing and critic")
    common.add_argument("--agent-model", help="provider:model the generated agent runs on")
    common.add_argument("--judge-model", help="provider:model for the judge (use a different model than the agent)")
    common.add_argument("--budget", type=int, help="token budget for the whole run")
    common.add_argument("--mock", action="store_true", help="offline mock models (smoke test only)")
    common.add_argument("--no-cache", action="store_true", help="disable the model response cache")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", parents=[common], help="run the factory")
    b.add_argument("--brief", required=True, help="path to a text file with the brief, or the brief itself")
    b.add_argument("--docs", required=True, help="folder of documents")
    b.add_argument("--out", required=True, help="output run folder")
    b.add_argument("--interactive", action="store_true", help="ask the clarifying questions in the terminal (default: unattended, defaults recorded as assumptions)")
    b.add_argument("--review", action="store_true", help="human checkpoint: approve or edit requirements before generation")
    b.add_argument("--tournament", action="store_true", help="generate two system prompts and let the dev eval set pick the winner")
    b.add_argument("--seed", type=int, default=7)
    b.set_defaults(fn=cmd_build)

    c = sub.add_parser("chat", parents=[common], help="chat with a generated agent")
    c.add_argument("definition", help="agent_definition.json or its run folder")
    c.add_argument("--question", "-q", help="ask one question and exit")
    c.set_defaults(fn=cmd_chat)

    e = sub.add_parser("eval", parents=[common], help="re-run an eval set against a definition")
    e.add_argument("definition")
    e.add_argument("--evalset", required=True)
    e.set_defaults(fn=cmd_eval)

    r = sub.add_parser("regress", parents=[common], help="documents changed: rebuild and re-run the old eval set")
    r.add_argument("--old", required=True, help="old run folder")
    r.add_argument("--docs", required=True, help="new document folder")
    r.add_argument("--out", required=True)
    r.set_defaults(fn=cmd_regress)

    k = sub.add_parser("check", parents=[common], help="check API keys and models")
    k.set_defaults(fn=cmd_check)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
