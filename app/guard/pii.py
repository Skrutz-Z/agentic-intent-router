"""PII detection and redaction with Microsoft Presidio (MIT).

By default Presidio runs its pattern recognizers on a blank spaCy pipeline, because the
spaCy NER models are distributed outside PyPI. Set pii.spacy_model to enable NER.
If Presidio cannot be imported, a conservative regex fallback is used so PII is never
stored raw.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from app.config import PIICfg

log = logging.getLogger(__name__)

_FALLBACK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL_ADDRESS", re.compile(r"\b[\w.+\-]+@[\w\-]+\.[\w.\-]+\b")),
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ \-]?){13,19}\b")),
    ("US_SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("PHONE_NUMBER", re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.\-]?)?\(?\d{3}\)?[\s.\-]\d{3}[\s.\-]\d{4}\b")),
    ("IP_ADDRESS", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("IBAN_CODE", re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")),
]

# Placeholders we insert ourselves must never be re-flagged.
_PLACEHOLDER = re.compile(r"<[A-Z_]+>")


@dataclass
class RedactionResult:
    text: str
    entities: list[str] = field(default_factory=list)

    @property
    def found(self) -> bool:
        return bool(self.entities)


class PIIRedactor:
    def __init__(self, cfg: PIICfg):
        self.cfg = cfg
        self.backend = "disabled"
        self._analyzer: Any = None
        self._anonymizer: Any = None
        if cfg.enabled:
            try:
                self._build_presidio()
                self.backend = "presidio"
            except Exception as exc:  # pragma: no cover - depends on environment
                log.warning("Presidio unavailable (%s); using regex PII fallback", exc)
                self.backend = "regex"

    def _build_presidio(self) -> None:
        from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
        from presidio_analyzer.nlp_engine import NlpEngineProvider, SpacyNlpEngine
        from presidio_anonymizer import AnonymizerEngine

        if self.cfg.spacy_model:  # pragma: no cover - optional
            provider = NlpEngineProvider(
                nlp_configuration={"nlp_engine_name": "spacy", "models": [{"lang_code": "en", "model_name": self.cfg.spacy_model}]}
            )
            engine = provider.create_engine()
        else:
            engine = _BlankSpacyEngine()
            engine.load()
        registry = RecognizerRegistry(supported_languages=["en"])
        registry.load_predefined_recognizers(nlp_engine=engine, languages=["en"])
        # Conservative extra: any SSN-shaped token (Presidio skips well-known "test" SSNs).
        from presidio_analyzer import Pattern, PatternRecognizer

        registry.add_recognizer(
            PatternRecognizer(supported_entity="US_SSN", patterns=[Pattern("ssn_shape", r"\b\d{3}-\d{2}-\d{4}\b", 0.6)])
        )
        self._analyzer = AnalyzerEngine(nlp_engine=engine, registry=registry, supported_languages=["en"])
        self._anonymizer = AnonymizerEngine()
        _ = SpacyNlpEngine  # keep import referenced for type checkers

    def analyze(self, text: str) -> list[tuple[str, int, int]]:
        if not self.cfg.enabled or not text:
            return []
        if self.backend == "presidio":
            results = self._analyzer.analyze(
                text=text, language="en", entities=self.cfg.entities, score_threshold=self.cfg.score_threshold
            )
            spans = [(r.entity_type, r.start, r.end) for r in results]
        else:
            spans = [(name, m.start(), m.end()) for name, rx in _FALLBACK_PATTERNS for m in rx.finditer(text)]
        return [s for s in spans if not _PLACEHOLDER.fullmatch(text[s[1] : s[2]])]

    def redact(self, text: str) -> RedactionResult:
        spans = self.analyze(text)
        if not spans:
            return RedactionResult(text=text)
        # Resolve overlaps: keep longest span first, then apply right-to-left.
        spans.sort(key=lambda s: (s[1], -(s[2] - s[1])))
        kept: list[tuple[str, int, int]] = []
        last_end = -1
        for ent, start, end in spans:
            if start >= last_end:
                kept.append((ent, start, end))
                last_end = end
        out = text
        for ent, start, end in reversed(kept):
            out = out[:start] + f"<{ent}>" + out[end:]
        return RedactionResult(text=out, entities=sorted({e for e, _, _ in kept}))


def _make_blank_engine_class() -> type:
    from presidio_analyzer.nlp_engine import SpacyNlpEngine

    class BlankSpacyEngine(SpacyNlpEngine):  # type: ignore[misc]
        """SpacyNlpEngine backed by spacy.blank('en'): tokenization only, no NER download."""

        def __init__(self) -> None:
            super().__init__(models=[{"lang_code": "en", "model_name": "blank"}])

        def load(self) -> None:
            import spacy

            self.nlp = {"en": spacy.blank("en")}

    return BlankSpacyEngine


class _BlankSpacyEngine:
    """Lazy proxy so presidio is only imported when PII is enabled."""

    def __new__(cls) -> Any:  # type: ignore[misc]
        return _make_blank_engine_class()()
