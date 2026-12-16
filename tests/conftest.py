"""Shared fixtures. Unit tests never need Ollama or the MiniLM download:
the LLM is mocked and the embedder is the deterministic hashing fallback."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, load_settings
from app.container import Container, build_container
from app.guard.pii import PIIRedactor
from app.main import create_app
from app.models import LLMClassification, LLMIntent
from app.understanding.embedder import HashingEmbedder
from app.understanding.llm import MockLLM

USER_KEY = "user-key-0123456789abcdef"
REVIEWER_KEY = "reviewer-key-0123456789abcdef"
FIXED_NOW = datetime(2026, 12, 15, 10, 0)  # a Tuesday


@pytest.fixture(scope="session")
def redactor() -> PIIRedactor:
    return PIIRedactor(load_settings().config.pii)


@pytest.fixture(scope="session")
def embedder() -> HashingEmbedder:
    return HashingEmbedder()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = load_settings()
    s.user_keys = {USER_KEY: "alice"}
    s.reviewer_keys = {REVIEWER_KEY: "rita"}
    s.config.app.db_path = str(tmp_path / "test.db")
    return s


@pytest.fixture
def make_container(settings: Settings, redactor: PIIRedactor, embedder: HashingEmbedder, tmp_path: Path) -> Callable[..., Container]:
    def _make(llm: MockLLM | None = None, **overrides: object) -> Container:
        c = build_container(settings, llm=llm, embedder=embedder, db_path=str(tmp_path / "test.db"), redactor=redactor, **overrides)  # type: ignore[arg-type]
        c.orchestrator.now_fn = lambda: FIXED_NOW
        return c

    return _make


@pytest.fixture
def offline(make_container: Callable[..., Container]) -> Container:
    return make_container(llm=MockLLM(available=False))


@pytest.fixture
def online_mock() -> MockLLM:
    return MockLLM(available=True)


@pytest.fixture
def client(offline: Container) -> Iterator[TestClient]:
    app = create_app(offline, start_health_thread=False)
    with TestClient(app, base_url="http://localhost:8000") as tc:
        yield tc


def cls(*intents: tuple[str, float] | tuple[str, float, dict[str, str]], confidence: float = 0.9, risk: str = "low") -> LLMClassification:
    items = [LLMIntent(name=i[0], confidence=i[1], slots=(i[2] if len(i) > 2 else {})) for i in intents]  # type: ignore[misc]
    return LLMClassification(intents=items, confidence=confidence, reasoning_summary="test", risk_level=risk)  # type: ignore[arg-type]


U = {"X-API-Key": USER_KEY}
R = {"X-API-Key": REVIEWER_KEY}
