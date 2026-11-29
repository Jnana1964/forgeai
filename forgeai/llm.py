"""One small, provider agnostic chat client used by every stage.

What it does that a bare API call does not:
* client side pacing against tokens per minute and requests per minute (free tiers are tight),
* honours 429 retry hints, but gives up loudly when the wait is long (daily quota gone),
* a disk cache keyed on the full request, so a crashed run resumes for free and reruns are reproducible,
* a shared token budget across all roles (stretch goal: budget enforcement),
* JSON extraction plus one repair round trip, because small models break JSON,
* a log line per call (task, model, tokens, latency, cache hit) written to llm_calls.jsonl.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests

from .config import PROVIDERS, ModelSpec, Settings


class LLMError(RuntimeError):
    pass


class QuotaExhausted(RuntimeError):
    """Provider says wait longer than we are willing to (usually a daily cap)."""


class BudgetExceeded(RuntimeError):
    """The run hit its own token budget."""


class AuthError(RuntimeError):
    """API key missing, invalid or revoked. Fatal: results after this point would be meaningless."""


class LLMFormatError(LLMError):
    """The model did not return parseable JSON even after a repair attempt."""


@dataclass
class Budget:
    limit: int
    used: int = 0
    calls: int = 0
    cache_hits: int = 0
    by_role: dict = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def charge(self, role: str, tokens: int, cached: bool) -> None:
        with self.lock:
            self.calls += 1
            r = self.by_role.setdefault(role, {"tokens": 0, "calls": 0, "cache_hits": 0})
            r["calls"] += 1
            if cached:
                self.cache_hits += 1
                r["cache_hits"] += 1
                return
            self.used += tokens
            r["tokens"] += tokens

    def check(self) -> None:
        if self.limit and self.used >= self.limit:
            raise BudgetExceeded(f"Token budget exhausted: {self.used} of {self.limit} tokens used")

    def summary(self) -> dict:
        return {"limit": self.limit, "used": self.used, "calls": self.calls, "cache_hits": self.cache_hits, "by_role": self.by_role}


class _Pacer:
    """Sliding 60 second window per model."""

    _instances: dict[str, "_Pacer"] = {}

    def __init__(self, tpm: int, rpm: int):
        self.tpm, self.rpm = tpm, rpm
        self.events: deque[tuple[float, int]] = deque()
        self.lock = threading.Lock()

    @classmethod
    def for_model(cls, key: str, tpm: int, rpm: int) -> "_Pacer":
        if key not in cls._instances:
            cls._instances[key] = cls(tpm, rpm)
        return cls._instances[key]

    def wait(self, est_tokens: int) -> None:
        while True:
            with self.lock:
                now = time.time()
                while self.events and now - self.events[0][0] > 60:
                    self.events.popleft()
                used = sum(t for _, t in self.events)
                if len(self.events) < self.rpm * 0.9 and used + est_tokens <= self.tpm * 0.85:
                    self.events.append((now, est_tokens))
                    return
                sleep_for = 61 - (now - self.events[0][0]) if self.events else 1
            time.sleep(max(0.5, min(sleep_for, 30)))

    def correct(self, est: int, actual: int) -> None:
        with self.lock:
            for i in range(len(self.events) - 1, -1, -1):
                if self.events[i][1] == est:
                    self.events[i] = (self.events[i][0], actual)
                    break


def extract_json(text: str) -> Any:
    """Pull the first JSON object or array out of a model reply."""
    if text is None:
        raise ValueError("empty reply")
    t = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.IGNORECASE | re.MULTILINE).strip()
    try:
        return json.loads(t)
    except Exception:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start = t.find(opener)
        while start != -1:
            depth, in_str, esc = 0, False, False
            for i in range(start, len(t)):
                ch = t[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == opener:
                    depth += 1
                elif ch == closer:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(t[start : i + 1])
                        except Exception:
                            break
            start = t.find(opener, start + 1)
    raise ValueError("no JSON object found in reply")


def _parse_retry_after(resp: requests.Response) -> float:
    hdr = resp.headers.get("retry-after")
    if hdr:
        try:
            return float(hdr)
        except ValueError:
            pass
    m = re.search(r"try again in\s+(?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?", resp.text or "")
    if m and any(m.groups()):
        h, mnt, s = (float(x) if x else 0.0 for x in m.groups())
        return h * 3600 + mnt * 60 + s
    return 10.0


def _salvage_failed_generation(resp: requests.Response) -> str | None:
    try:
        gen = resp.json().get("error", {}).get("failed_generation")
    except Exception:
        return None
    if not gen:
        return None
    try:
        obj = json.loads(gen) if isinstance(gen, str) else gen
    except Exception:
        return gen if isinstance(gen, str) else None
    if isinstance(obj, dict) and "arguments" in obj:
        args = obj["arguments"]
        if isinstance(args, str):
            return args
        if isinstance(args, dict) and obj.get("name") and obj.get("name") not in args and obj["name"] != "tool_calls" and "tool_calls" not in args:
            return json.dumps({"tool_calls": [{"tool": obj["name"], "args": args}]})
        return json.dumps(args)
    return json.dumps(obj)


class LLM:
    def __init__(self, spec: str, role: str, settings: Settings, budget: Budget, log_path: Path | None = None):
        self.spec = ModelSpec.parse(spec)
        self.role = role
        self.settings = settings
        self.budget = budget
        self.log_path = log_path
        prov = PROVIDERS[self.spec.provider]
        self.base_url = prov["base_url"].rstrip("/")
        self.api_key = os.getenv(prov["key_env"]) if prov["key_env"] else None
        tpm = int(os.getenv(f"FORGEAI_TPM_{self.spec.provider.upper()}", prov["tpm"]))
        rpm = int(os.getenv(f"FORGEAI_RPM_{self.spec.provider.upper()}", prov["rpm"]))
        self.pacer = _Pacer.for_model(str(self.spec), tpm, rpm)
        self.cache_dir = Path(settings.cache_dir)
        if settings.cache_enabled:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        if prov["key_env"] and not self.api_key:
            raise LLMError(f"{prov['key_env']} is not set. Put it in .env (see .env.example).")

    @property
    def name(self) -> str:
        return str(self.spec)

    # public API -----------------------------------------------------------------
    def chat_json(self, messages: list[dict], task: str, temperature: float = 0.0, max_tokens: int = 1500) -> Any:
        text = self._chat(messages, task, temperature, max_tokens, json_mode=True)
        try:
            obj = extract_json(text)
            if not isinstance(obj, dict):
                raise ValueError("expected a JSON object")
            return obj
        except ValueError:
            repair = messages + [
                {"role": "assistant", "content": (text or "")[:4000]},
                {"role": "user", "content": "That reply was not valid JSON. Reply again with ONLY the JSON object, no prose, no code fences."},
            ]
            text2 = self._chat(repair, task + ":repair", temperature, max_tokens, json_mode=True)
            try:
                obj = extract_json(text2)
                if not isinstance(obj, dict):
                    raise ValueError("expected a JSON object")
                return obj
            except ValueError as e:
                raise LLMFormatError(f"{task}: model returned invalid JSON twice") from e

    def chat_text(self, messages: list[dict], task: str, temperature: float = 0.0, max_tokens: int = 1500) -> str:
        return self._chat(messages, task, temperature, max_tokens, json_mode=False)

    # internals ------------------------------------------------------------------
    def _cache_key(self, payload: dict) -> str:
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def _log(self, rec: dict) -> None:
        if self.log_path:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def _chat(self, messages, task, temperature, max_tokens, json_mode) -> str:
        payload = {"model": self.spec.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        key = self._cache_key({"p": self.spec.provider, **payload, "json": json_mode})
        cache_file = self.cache_dir / f"{key}.json"
        t0 = time.time()
        if self.settings.cache_enabled and cache_file.exists():
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            self.budget.charge(self.role, data.get("tokens", 0), cached=True)
            self._log({"task": task, "role": self.role, "model": self.name, "cached": True, "tokens": data.get("tokens", 0), "latency_s": 0})
            return data["text"]
        self.budget.check()
        if self.spec.provider == "mock":
            from .mock_llm import respond

            text, tokens = respond(task, messages), 0
        else:
            text, tokens = self._http(payload, json_mode, task)
        self.budget.charge(self.role, tokens, cached=False)
        if self.settings.cache_enabled:
            cache_file.write_text(json.dumps({"text": text, "tokens": tokens}, ensure_ascii=False), encoding="utf-8")
        self._log({"task": task, "role": self.role, "model": self.name, "cached": False, "tokens": tokens, "latency_s": round(time.time() - t0, 2)})
        return text

    def _http(self, payload: dict, json_mode: bool, task: str) -> tuple[str, int]:
        body = dict(payload)
        if "gpt-oss" in self.spec.model:
            body["reasoning_effort"] = "low"
        elif "qwen3" in self.spec.model and self.spec.provider == "groq":
            body["reasoning_format"] = "hidden"  # keep <think> text out of the JSON reply
            body["reasoning_effort"] = "none"  # thinking off: saves most of the daily token quota
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        est = int(sum(len(m["content"]) for m in payload["messages"]) / 3.5) + payload["max_tokens"] // 2
        attempts, dropped_json, bumped = 0, False, False
        while True:
            attempts += 1
            self.pacer.wait(est)
            try:
                resp = requests.post(f"{self.base_url}/chat/completions", json=body, headers=headers, timeout=self.settings.request_timeout_s)
            except requests.RequestException as e:
                if attempts >= 4:
                    raise LLMError(f"{task}: network error after retries: {e}") from e
                time.sleep(2 * attempts)
                continue
            if resp.status_code in (401, 403):
                raise AuthError(f"{self.name}: HTTP {resp.status_code} {resp.text[:200]}. Check the API key in .env; the run was stopped so no result is built on failed calls.")
            if resp.status_code == 429:
                wait = _parse_retry_after(resp)
                if wait > self.settings.max_rate_wait_s:
                    raise QuotaExhausted(f"{self.name}: provider asks to wait {wait:.0f}s (likely daily quota). Message: {resp.text[:300]}")
                time.sleep(wait + 1)
                continue
            if resp.status_code >= 500:
                if attempts >= 4:
                    raise LLMError(f"{task}: server error {resp.status_code}: {resp.text[:300]}")
                time.sleep(3 * attempts)
                continue
            if resp.status_code == 400 and "tool_use_failed" in resp.text:
                # Some hosted models emit our JSON as a native tool call; the provider rejects it but returns
                # the generation. Recover the JSON the model meant to send instead of failing the request.
                salvaged = _salvage_failed_generation(resp)
                if salvaged is not None:
                    return salvaged, est
            if resp.status_code == 400:
                txt = resp.text.lower()
                dropped = False
                for param in ("reasoning_effort", "reasoning_format"):
                    if param in txt and param in body:
                        body.pop(param)
                        dropped = True
                if dropped:
                    continue
                if json_mode and not dropped_json and ("response_format" in txt or "json" in txt):
                    # Some models reject JSON mode, or fail JSON validation server side; fall back to free text plus our parser.
                    body.pop("response_format", None)
                    dropped_json = True
                    continue
            if resp.status_code != 200:
                raise LLMError(f"{task}: HTTP {resp.status_code}: {resp.text[:400]}")
            data = resp.json()
            msg = data["choices"][0]["message"]
            text = msg.get("content") or ""
            tokens = int(data.get("usage", {}).get("total_tokens", est))
            self.pacer.correct(est, tokens)
            if not text.strip() and not bumped:
                # reasoning models can spend the whole allowance thinking; give them more room once
                body["max_tokens"] = int(body["max_tokens"] * 2)
                bumped = True
                continue
            return text, tokens


class LLMSet:
    """The three roles a run needs, sharing one budget and one call log."""

    def __init__(self, settings: Settings, log_path: Path | None = None, budget: Budget | None = None):
        self.settings = settings
        self.budget = budget or Budget(limit=settings.token_budget)
        self.factory = LLM(settings.factory_model, "factory", settings, self.budget, log_path)
        self.agent = LLM(settings.agent_model, "agent", settings, self.budget, log_path)
        self.judge = LLM(settings.judge_model, "judge", settings, self.budget, log_path)

    def describe(self) -> dict:
        return {"factory": self.factory.name, "agent": self.agent.name, "judge": self.judge.name}
