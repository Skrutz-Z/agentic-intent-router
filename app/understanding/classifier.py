"""Stage 2: hybrid intent understanding (embeddings first, LLM only when unsure)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from app.config import RoutingCfg
from app.models import IntentPrediction
from app.registry import Registry
from app.understanding.llm import LLMClient, LLMError, LLMStatus, LLMTimeout, LLMUnavailable
from app.understanding.segmenter import Segmented
from app.understanding.semantic import SemanticMatcher, SemanticResult

log = logging.getLogger(__name__)

_COMPOUND_CUE = re.compile(r"\b(and|then|also|plus|after that)\b|;|&", re.I)


@dataclass
class Understanding:
    predictions: list[IntentPrediction]
    confidence: float
    used_llm: bool = False
    llm_error: str | None = None
    reasoning: str | None = None
    risk_level: str = "low"
    llm_slots: dict[str, dict[str, str]] = field(default_factory=dict)
    semantic: SemanticResult | None = None
    alternatives: list[str] = field(default_factory=list)


class IntentUnderstanding:
    def __init__(self, registry: Registry, matcher: SemanticMatcher, llm: LLMClient | None, status: LLMStatus, cfg: RoutingCfg) -> None:
        self.registry = registry
        self.matcher = matcher
        self.llm = llm
        self.status = status
        self.cfg = cfg

    # ---- semantic-only path ----
    def _semantic(self, seg: Segmented) -> tuple[list[IntentPrediction], float, SemanticResult]:
        whole = self.matcher.match(seg.instruction or seg.full_text[:300])
        preds = [IntentPrediction(name=whole.top.intent, confidence=whole.top.prob, source="semantic", clause=seg.instruction)]
        conf = whole.top.prob
        if len(seg.clauses) > 1:
            clause_preds: list[IntentPrediction] = []
            for clause in seg.clauses:
                r = self.matcher.match(clause)
                if r.top.prob < self.cfg.multi_intent_min_confidence:
                    clause_preds = []
                    break
                if clause_preds and clause_preds[-1].name == r.top.intent:
                    clause_preds[-1].clause += f" and {clause}"
                    continue
                clause_preds.append(IntentPrediction(name=r.top.intent, confidence=r.top.prob, source="semantic", clause=clause))
            if len(clause_preds) > 1:
                preds = clause_preds
                conf = min(p.confidence for p in clause_preds)
        return preds, conf, whole

    def _needs_llm(self, preds: list[IntentPrediction], conf: float, whole: SemanticResult, seg: Segmented) -> bool:
        if conf < self.cfg.llm_skip_confidence:
            return True
        if len(preds) == 1 and whole.margin < self.cfg.llm_skip_margin:
            return True
        # compound wording that the clause splitter could not separate
        return len(preds) == 1 and len(seg.clauses) > 1 and bool(_COMPOUND_CUE.search(seg.instruction))

    def understand(self, seg: Segmented, allow_llm: bool = True) -> Understanding:
        preds, conf, whole = self._semantic(seg)
        result = Understanding(predictions=preds, confidence=conf, semantic=whole)
        result.alternatives = [s.intent for s in whole.ranked[1:3] if s.prob >= self.cfg.escalation_threshold]

        if allow_llm and self.llm is not None and self.status.online and self._needs_llm(preds, conf, whole, seg):
            try:
                cls = self.llm.classify(seg.instruction, seg.payload, self.registry.all())
                result.used_llm = True
                result.reasoning = cls.reasoning_summary
                result.risk_level = cls.risk_level
                self._combine(result, cls, whole, seg)
            except LLMTimeout as exc:
                result.llm_error = f"timeout: {exc}"
            except LLMUnavailable as exc:
                result.llm_error = f"unavailable: {exc}"
                self.status.mark_offline(str(exc))
            except LLMError as exc:
                result.llm_error = f"invalid output: {exc}"

        if result.predictions and result.confidence < self.cfg.escalation_threshold and result.predictions[0].name != self.registry.fallback:
            result.alternatives = [p.name for p in result.predictions] + result.alternatives
            result.predictions = [
                IntentPrediction(name=self.registry.fallback, confidence=result.confidence, source="fallback", clause=seg.instruction)
            ]
        return result

    def _combine(self, result: Understanding, cls, whole: SemanticResult, seg: Segmented) -> None:  # noqa: ANN001
        llm_intents = [i for i in cls.intents if i.name in self.registry]
        if not llm_intents:
            return  # keep semantic result
        preds: list[IntentPrediction] = []
        sem_by_clause = {p.name: p for p in result.predictions}
        for li in llm_intents:
            if any(p.name == li.name for p in preds):
                continue
            sem_prob = whole.prob_of(li.name)
            clause = seg.instruction
            if li.name in sem_by_clause:
                sem_prob = max(sem_prob, sem_by_clause[li.name].confidence)
                clause = sem_by_clause[li.name].clause
            elif len(seg.clauses) > 1:
                scored = [(self.matcher.match(c).prob_of(li.name), c) for c in seg.clauses]
                best_prob, clause = max(scored)
                sem_prob = max(sem_prob, best_prob)
            llm_conf = min(li.confidence, cls.confidence) if len(llm_intents) == 1 else li.confidence
            combined = self.cfg.semantic_weight * sem_prob + self.cfg.llm_weight * llm_conf
            if li.name == whole.top.intent or li.name in sem_by_clause:
                combined += self.cfg.agreement_bonus
            if li.name == self.registry.fallback:
                combined = max(combined, llm_conf * self.cfg.llm_weight + self.cfg.escalation_threshold)
            preds.append(IntentPrediction(name=li.name, confidence=round(min(1.0, combined), 4), source="combined", clause=clause))
            if li.slots:
                result.llm_slots[li.name] = li.slots
        result.predictions = preds
        result.confidence = min(p.confidence for p in preds)
