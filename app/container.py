"""Builds and wires all pipeline components (dependency injection for app + tests + eval)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.audit import AuditLog
from app.config import Settings, load_settings
from app.guard.input_guard import InputGuard
from app.guard.output_guard import OutputGuard
from app.guard.pii import PIIRedactor
from app.handlers import HANDLERS
from app.hitl import ReviewQueue
from app.pipeline import Orchestrator
from app.policies import PolicySet, load_policies
from app.registry import Registry
from app.storage import Database
from app.understanding.classifier import IntentUnderstanding
from app.understanding.embedder import Embedder, build_embedder
from app.understanding.llm import LLMClient, LLMStatus, OllamaClient
from app.understanding.semantic import SemanticMatcher


@dataclass
class Container:
    settings: Settings
    registry: Registry
    policies: PolicySet
    db: Database
    audit: AuditLog
    reviews: ReviewQueue
    status: LLMStatus
    llm: LLMClient | None
    embedder: Embedder
    redactor: PIIRedactor
    orchestrator: Orchestrator


_LLM_DEFAULT: Any = object()


def build_container(
    settings: Settings | None = None,
    llm: LLMClient | Any | None = _LLM_DEFAULT,
    embedder: Embedder | None = None,
    db_path: str | None = None,
    check_llm: bool = True,
    redactor: PIIRedactor | None = None,
) -> Container:
    settings = settings or load_settings()
    cfg = settings.config
    registry = Registry.load(settings.path(cfg.app.registry_path), known_handlers=set(HANDLERS))
    policies = load_policies(settings)
    db = Database(db_path or settings.path(cfg.app.db_path))
    audit = AuditLog(db)
    reviews = ReviewQueue(db, audit, registry.names)

    if llm is _LLM_DEFAULT:
        llm = OllamaClient(
            settings.ollama_base_url,
            settings.ollama_model,
            timeout_s=cfg.llm.timeout_s,
            classify_max_tokens=cfg.llm.classify_max_tokens,
            generate_max_tokens=cfg.llm.generate_max_tokens,
            temperature=cfg.llm.temperature,
            keep_alive=cfg.llm.keep_alive,
        )
    status = LLMStatus(llm, cfg.llm.health_check_interval_s)
    if check_llm:
        status.refresh()

    embedder = embedder or build_embedder(cfg.embeddings)
    matcher = SemanticMatcher(registry, embedder, cfg.routing)
    redactor = redactor or PIIRedactor(cfg.pii)
    demo_path = settings.path(cfg.app.demo_data_path)
    demo_data = json.loads(demo_path.read_text(encoding="utf-8")) if demo_path.exists() else {}

    orch = Orchestrator(
        settings=settings,
        registry=registry,
        input_guard=InputGuard(settings, redactor, policies),
        output_guard=OutputGuard(redactor, policies),
        understanding=IntentUnderstanding(registry, matcher, llm, status, cfg.routing),
        llm=llm,
        status=status,
        db=db,
        audit=audit,
        reviews=reviews,
        demo_data=demo_data,
        embedder_name=embedder.name,
    )
    return Container(settings, registry, policies, db, audit, reviews, status, llm, embedder, redactor, orch)
