"""Runtime configuration, read from environment variables (and a .env file if present).

Models are written as "provider:model", for example "groq:openai/gpt-oss-20b".
Defaults use the three text models on the Groq free tier, one per role (each has its own daily quota).
Each factory role can use a different model, which matters for two reasons:
1. the judge should not be the same model as the agent it grades (self preference),
2. free tier quotas are per model, so splitting roles splits the load.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # dotenv is optional
    pass


PROVIDERS = {
    "groq": {"base_url": "https://api.groq.com/openai/v1", "key_env": "GROQ_API_KEY", "tpm": 8000, "rpm": 30},
    "cerebras": {"base_url": "https://api.cerebras.ai/v1", "key_env": "CEREBRAS_API_KEY", "tpm": 60000, "rpm": 30},
    "ollama": {"base_url": "http://localhost:11434/v1", "key_env": None, "tpm": 10**9, "rpm": 10**6},
    "openai_compat": {
        "base_url": os.getenv("OPENAI_COMPAT_BASE_URL", ""),
        "key_env": "OPENAI_COMPAT_API_KEY",
        "tpm": int(os.getenv("OPENAI_COMPAT_TPM", "100000")),
        "rpm": int(os.getenv("OPENAI_COMPAT_RPM", "60")),
    },
    "mock": {"base_url": "", "key_env": None, "tpm": 10**9, "rpm": 10**9},
}


@dataclass
class ModelSpec:
    provider: str
    model: str

    @classmethod
    def parse(cls, spec: str) -> "ModelSpec":
        if ":" not in spec:
            raise ValueError(f"Model spec must look like provider:model, got {spec!r}")
        provider, model = spec.split(":", 1)
        if provider not in PROVIDERS:
            raise ValueError(f"Unknown provider {provider!r}. Known: {', '.join(PROVIDERS)}")
        return cls(provider, model)

    def __str__(self) -> str:
        return f"{self.provider}:{self.model}"


@dataclass
class Settings:
    factory_model: str = field(default_factory=lambda: os.getenv("FORGEAI_FACTORY_MODEL", "groq:openai/gpt-oss-120b"))
    agent_model: str = field(default_factory=lambda: os.getenv("FORGEAI_AGENT_MODEL", "groq:openai/gpt-oss-20b"))
    judge_model: str = field(default_factory=lambda: os.getenv("FORGEAI_JUDGE_MODEL", "groq:qwen/qwen3.8-27b"))
    cache_enabled: bool = field(default_factory=lambda: os.getenv("FORGEAI_CACHE", "1") == "1")
    cache_dir: str = field(default_factory=lambda: os.getenv("FORGEAI_CACHE_DIR", ".forgeai_cache"))
    token_budget: int = field(default_factory=lambda: int(os.getenv("FORGEAI_TOKEN_BUDGET", "350000")))
    max_rate_wait_s: float = field(default_factory=lambda: float(os.getenv("FORGEAI_MAX_RATE_WAIT", "90")))
    request_timeout_s: float = field(default_factory=lambda: float(os.getenv("FORGEAI_TIMEOUT", "90")))

    def with_overrides(self, **kw) -> "Settings":
        data = dict(self.__dict__)
        data.update({k: v for k, v in kw.items() if v is not None})
        return Settings(**data)

    def use_mock(self) -> "Settings":
        return self.with_overrides(factory_model="mock:mock", agent_model="mock:mock", judge_model="mock:mock")
