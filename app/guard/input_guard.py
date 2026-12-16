"""Stage 1: input guard. Normalize, enforce limits, screen for injection, redact PII."""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from app.config import Settings
from app.guard import injection
from app.guard.pii import PIIRedactor
from app.policies import PolicySet

log = logging.getLogger(__name__)

_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\u00ad]")  # zero-width, bidi overrides, soft hyphen
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class InputRejected(ValueError):
    def __init__(self, reason: str, status_code: int = 422) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code


@dataclass
class InputGuardResult:
    redacted: str
    pii_entities: list[str]
    injection: injection.InjectionResult
    policy_escalations: list[str] = field(default_factory=list)
    llm_guard_score: float | None = None


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = _INVISIBLE.sub("", text)
    text = _CONTROL.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


class InputGuard:
    def __init__(self, settings: Settings, redactor: PIIRedactor, policies: PolicySet) -> None:
        self.settings = settings
        self.redactor = redactor
        self.policies = policies
        self._llm_guard: Any = None
        cfg = settings.config.guard.llm_guard
        if cfg.enabled:  # pragma: no cover - optional heavy dependency
            try:
                from llm_guard.input_scanners import PromptInjection

                self._llm_guard = PromptInjection(threshold=cfg.threshold)
            except Exception as exc:
                log.warning("LLM Guard enabled but unavailable (%s); heuristics only", exc)

    def check(self, raw: str) -> InputGuardResult:
        text = normalize(raw or "")
        if not text:
            raise InputRejected("Input is empty after normalization.")
        limit = self.settings.config.limits.max_input_chars
        if len(text) > limit:
            raise InputRejected(f"Input is too long ({len(text)} chars; limit {limit}).", status_code=413)

        inj = injection.scan(text, self.settings.config.guard.injection_threshold)
        llm_guard_score = None
        if self._llm_guard is not None:  # pragma: no cover - optional
            _, valid, risk = self._llm_guard.scan(text)
            llm_guard_score = float(risk)
            if not valid:
                inj.suspected = True
                inj.rules.append("llm_guard")
                inj.score = max(inj.score, float(risk))

        red = self.redactor.redact(text)
        escalations = self.policies.find_terms(text, self.policies.escalate_terms)
        return InputGuardResult(
            redacted=red.text,
            pii_entities=red.entities,
            injection=inj,
            policy_escalations=escalations,
            llm_guard_score=llm_guard_score,
        )
