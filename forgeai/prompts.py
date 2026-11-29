"""All model instructions live in /prompts as plain markdown files and are committed with the repo.

Every call is: system = the prompt file, user = a JSON block with the inputs. Structured inputs keep
small models from confusing instructions with data, and keep the prompts reviewable.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"


@lru_cache(maxsize=None)
def load(name: str) -> str:
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8").strip()


def messages(name: str, payload: dict, system_override: str | None = None) -> list[dict]:
    return [
        {"role": "system", "content": system_override if system_override is not None else load(name)},
        {"role": "user", "content": "INPUT:\n```json\n" + json.dumps(payload, ensure_ascii=False, indent=1) + "\n```\nReturn JSON only."},
    ]
