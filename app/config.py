"""Configuration loading: config.yaml (thresholds, paths) + .env (secrets, model)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, Field, model_validator

ROOT = Path(__file__).resolve().parent.parent

_CACHE_ENV_DEFAULTS = {
    "HF_HOME": ".cache/hf",
    "SENTENCE_TRANSFORMERS_HOME": ".cache/hf",
    "TLDEXTRACT_CACHE": ".cache/tldextract",
}


def configure_cache_env(env: dict[str, str | None] | None = None) -> None:
    """Keep every model/cache download inside the project folder; disable telemetry."""
    env = env or {}
    for key, default in _CACHE_ENV_DEFAULTS.items():
        value = env.get(key) or os.environ.get(key) or default
        path = Path(value)
        if not path.is_absolute():
            path = ROOT / path
        os.environ[key] = str(path)
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")


class AppCfg(BaseModel):
    name: str = "Intent Router"
    db_path: str = "data/intent_router.db"
    registry_path: str = "app/registry/intents.yaml"
    demo_data_path: str = "data/demo_records.json"
    timezone: str = "local"


class LimitsCfg(BaseModel):
    max_input_chars: int = Field(8000, ge=10)
    max_body_bytes: int = Field(32768, ge=1024)
    rate_limit_per_minute: int = Field(30, ge=1)
    reviewer_rate_limit_per_minute: int = Field(120, ge=1)


class LLMGuardCfg(BaseModel):
    enabled: bool = False
    threshold: float = Field(0.9, ge=0, le=1)


class GuardCfg(BaseModel):
    injection_threshold: float = Field(0.5, ge=0, le=1)
    llm_guard: LLMGuardCfg = LLMGuardCfg()


class PIICfg(BaseModel):
    enabled: bool = True
    spacy_model: str | None = None
    score_threshold: float = Field(0.4, ge=0, le=1)
    entities: list[str] = Field(default_factory=lambda: ["EMAIL_ADDRESS", "PHONE_NUMBER", "CREDIT_CARD", "IBAN_CODE", "IP_ADDRESS", "US_SSN"])


class EmbeddingsCfg(BaseModel):
    model: str = "sentence-transformers/all-MiniLM-L6-v2"
    backend: Literal["auto", "sentence-transformers", "fastembed", "hashing"] = "auto"
    cache_dir: str = ".cache/hf"


class RoutingCfg(BaseModel):
    calibration_midpoint: float = 0.38
    calibration_k: float = 12.0
    llm_skip_confidence: float = Field(0.80, ge=0, le=1)
    llm_skip_margin: float = Field(0.06, ge=0, le=1)
    route_threshold: float = Field(0.55, ge=0, le=1)
    clarify_threshold: float = Field(0.55, ge=0, le=1)
    escalation_threshold: float = Field(0.30, ge=0, le=1)
    multi_intent_min_confidence: float = Field(0.55, ge=0, le=1)
    semantic_weight: float = Field(0.45, ge=0, le=1)
    llm_weight: float = Field(0.55, ge=0, le=1)
    agreement_bonus: float = Field(0.10, ge=0, le=1)
    keyword_boost: float = Field(0.12, ge=0, le=0.5)
    keyword_boost_extra: float = Field(0.04, ge=0, le=0.5)
    keyword_boost_cap: float = Field(0.20, ge=0, le=0.5)

    @model_validator(mode="after")
    def _ordering(self) -> RoutingCfg:
        if self.escalation_threshold > self.clarify_threshold:
            raise ValueError("escalation_threshold must be <= clarify_threshold")
        return self


class LLMCfg(BaseModel):
    provider: Literal["ollama"] = "ollama"
    base_url_env: str = "OLLAMA_BASE_URL"
    model_env: str = "OLLAMA_MODEL"
    default_base_url: str = "http://127.0.0.1:11434"
    default_model: str = "qwen2.5:7b-instruct"
    timeout_s: float = Field(25, gt=0)
    classify_max_tokens: int = Field(200, ge=16)
    generate_max_tokens: int = Field(320, ge=16)
    temperature: float = Field(0.0, ge=0, le=2)
    health_check_interval_s: float = Field(30, gt=0)
    keep_alive: str = Field("30m", pattern=r"^\d+[smh]?$")


class HITLCfg(BaseModel):
    enabled: bool = True
    escalate_on_high_risk: bool = True
    escalate_on_side_effects: bool = True
    escalate_on_injection: bool = True
    escalate_on_low_confidence: bool = True


class RetentionCfg(BaseModel):
    days: int = Field(30, ge=1)


class PoliciesCfg(BaseModel):
    dir: str = "policies"
    files: dict[str, str] = Field(default_factory=dict)
    placeholder_marker: str = "PLACEHOLDER – pending company policy"


class BrandingCfg(BaseModel):
    """Brand and product names live here (one place). Env APP_NAME / PRODUCT_NAME override them."""

    name: str = "Momentuum blue"  # always written exactly like this (lowercase "blue")
    product: str = "Intent Router"
    tagline: str = "Say it once. It routes the rest."
    description: str = "A bring-your-own-key AI assistant that works out what you mean before it answers."
    logo_alt: str = "Momentuum blue, a Coforge Company"
    footer: str = "© 2026 Momentuum blue - A Coforge Company. Internal demo."

    @property
    def title(self) -> str:
        return f"{self.name} · {self.product}"

    def public(self) -> dict[str, str]:
        return self.model_dump() | {"title": self.title}


class ProvidersCfg(BaseModel):
    enabled: list[str] = Field(default_factory=lambda: ["openai", "anthropic", "gemini", "mistral", "groq", "openrouter", "custom", "ollama", "mock"])
    timeout_s: float = Field(60, gt=0)
    router_timeout_s: float = Field(20, gt=0)
    allow_private_endpoints: bool = False  # env ALLOW_PRIVATE_ENDPOINTS=1
    enable_mock_provider: bool = False  # env ENABLE_MOCK_PROVIDER=1 (demos, tests, screenshots)
    curated_models: dict[str, list[str]] = Field(default_factory=dict)


class ChatCfg(BaseModel):
    max_tokens_default: int = Field(1024, ge=16)
    max_tokens_cap: int = Field(4096, ge=16)  # hard server-side cap, whatever the client asks for
    router_max_tokens: int = Field(300, ge=64)
    history_turns: int = Field(12, ge=1)  # previous messages sent to the provider
    history_chars: int = Field(16000, ge=1000)
    require_https_for_keys: bool = True  # provider keys only over HTTPS (loopback exempt for local dev)
    trust_proxy_headers: bool = False  # env TRUST_PROXY_HEADERS=1 behind a TLS-terminating proxy


class PriceCfg(BaseModel):
    input: float = Field(..., ge=0)  # USD per 1M input tokens
    output: float = Field(..., ge=0)  # USD per 1M output tokens


class Config(BaseModel):
    app: AppCfg = AppCfg()
    branding: BrandingCfg = BrandingCfg()
    providers: ProvidersCfg = ProvidersCfg()
    chat: ChatCfg = ChatCfg()
    pricing: dict[str, PriceCfg] = Field(default_factory=dict)
    limits: LimitsCfg = LimitsCfg()
    guard: GuardCfg = GuardCfg()
    pii: PIICfg = PIICfg()
    embeddings: EmbeddingsCfg = EmbeddingsCfg()
    routing: RoutingCfg = RoutingCfg()
    llm: LLMCfg = LLMCfg()
    hitl: HITLCfg = HITLCfg()
    retention: RetentionCfg = RetentionCfg()
    policies: PoliciesCfg = PoliciesCfg()


def _parse_keys(raw: str | None) -> dict[str, str]:
    """Parse 'name:key,name2:key2' into {key: name}. Placeholder keys are ignored."""
    keys: dict[str, str] = {}
    for item in (raw or "").split(","):
        item = item.strip()
        if not item or ":" not in item:
            continue
        name, key = item.split(":", 1)
        name, key = name.strip(), key.strip()
        if not key or key.startswith("REPLACE_WITH") or len(key) < 16:
            continue
        keys[key] = name
    return keys


@dataclass
class Settings:
    config: Config
    user_keys: dict[str, str] = field(default_factory=dict)
    reviewer_keys: dict[str, str] = field(default_factory=dict)
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b-instruct"

    def path(self, rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else ROOT / p


def load_settings(config_path: str | Path | None = None, env_file: str | Path | None = None) -> Settings:
    cfg_path = Path(config_path) if config_path else ROOT / "config.yaml"
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
    config = Config.model_validate(raw or {})

    env_path = Path(env_file) if env_file else ROOT / ".env"
    file_env = dotenv_values(env_path) if env_path.exists() else {}

    def env(name: str) -> str | None:
        return os.environ.get(name) or file_env.get(name)

    configure_cache_env({k: env(k) for k in _CACHE_ENV_DEFAULTS})
    truthy = {"1", "true", "yes", "on"}
    if env("APP_NAME"):
        config.branding.name = str(env("APP_NAME"))[:40]
    if env("ALLOW_PRIVATE_ENDPOINTS") is not None:
        config.providers.allow_private_endpoints = str(env("ALLOW_PRIVATE_ENDPOINTS")).lower() in truthy
    if env("ENABLE_MOCK_PROVIDER") is not None:
        config.providers.enable_mock_provider = str(env("ENABLE_MOCK_PROVIDER")).lower() in truthy
    if env("TRUST_PROXY_HEADERS") is not None:
        config.chat.trust_proxy_headers = str(env("TRUST_PROXY_HEADERS")).lower() in truthy
    if env("MAX_TOKENS_CAP"):
        config.chat.max_tokens_cap = max(16, int(str(env("MAX_TOKENS_CAP"))))
    if env("EMBEDDINGS_BACKEND"):
        config.embeddings.backend = str(env("EMBEDDINGS_BACKEND"))  # type: ignore[assignment]
    if env("PRODUCT_NAME"):
        config.branding.product = str(env("PRODUCT_NAME"))[:60]
    if env("DB_PATH"):
        config.app.db_path = str(env("DB_PATH"))
    return Settings(
        config=config,
        user_keys=_parse_keys(env("USER_API_KEYS")),
        reviewer_keys=_parse_keys(env("REVIEWER_API_KEYS")),
        ollama_base_url=env(config.llm.base_url_env) or config.llm.default_base_url,
        ollama_model=env(config.llm.model_env) or config.llm.default_model,
    )
