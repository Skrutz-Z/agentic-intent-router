"""Fast path: embedding similarity against registry examples."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

import numpy as np

from app.config import RoutingCfg
from app.registry import Registry
from app.understanding.embedder import Embedder


@dataclass
class SemanticScore:
    intent: str
    cosine: float
    prob: float


@dataclass
class SemanticResult:
    ranked: list[SemanticScore]

    @property
    def top(self) -> SemanticScore:
        return self.ranked[0]

    @property
    def margin(self) -> float:
        if len(self.ranked) < 2:
            return self.ranked[0].prob
        return self.ranked[0].prob - self.ranked[1].prob

    def prob_of(self, intent: str) -> float:
        return next((s.prob for s in self.ranked if s.intent == intent), 0.0)


def _near(a: str, b: str) -> bool:
    """True if a and b differ by at most one edit or one adjacent transposition (typo tolerance)."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diff = [i for i in range(la) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]
    short, long_ = (a, b) if la < lb else (b, a)
    i = j = 0
    skipped = False
    while i < len(short) and j < len(long_):
        if short[i] != long_[j]:
            if skipped:
                return False
            skipped = True
            j += 1
            continue
        i += 1
        j += 1
    return True


class KeywordCues:
    """Lexical cues from the registry. Multi-word cues match as phrases; single words also match typos (len >= 5)."""

    def __init__(self, registry: Registry) -> None:
        self.phrases: dict[str, list[re.Pattern[str]]] = {}
        self.words: dict[str, set[str]] = {}
        for spec in registry.routable():
            self.phrases[spec.name] = []
            self.words[spec.name] = set()
            for kw in spec.keywords:
                kw = kw.lower().strip()
                if " " in kw or not kw.isalnum():
                    self.phrases[spec.name].append(re.compile(rf"(?<![\w]){re.escape(kw)}(?![\w])"))
                else:
                    self.words[spec.name].add(kw)

    def hits(self, text: str) -> dict[str, int]:
        low = text.lower()
        tokens = set(re.findall(r"[a-z0-9']+", low))
        out: dict[str, int] = {}
        for intent, pats in self.phrases.items():
            n = sum(1 for p in pats if p.search(low))
            for w in self.words[intent]:
                if w in tokens or (len(w) >= 5 and any(len(t) >= 4 and _near(t, w) for t in tokens)):
                    n += 1
            if n:
                out[intent] = n
        return out


class SemanticMatcher:
    def __init__(self, registry: Registry, embedder: Embedder, cfg: RoutingCfg) -> None:
        self.registry = registry
        self.embedder = embedder
        self.cfg = cfg
        self.cues = KeywordCues(registry)
        self._labels: list[str] = []
        texts: list[str] = []
        for spec in registry.routable():
            for ex in [*spec.examples, spec.description]:
                texts.append(ex)
                self._labels.append(spec.name)
        self._matrix = embedder.encode(texts)
        self._intents = sorted(set(self._labels))
        self._label_idx = np.array([self._intents.index(lbl) for lbl in self._labels])

    def calibrate(self, cosine: float) -> float:
        z = self.cfg.calibration_k * (cosine - self.cfg.calibration_midpoint)
        return 1.0 / (1.0 + math.exp(-z))

    def match(self, text: str) -> SemanticResult:
        vec = self.embedder.encode([text])[0]
        sims = self._matrix @ vec
        best = np.full(len(self._intents), -1.0, dtype=np.float32)
        np.maximum.at(best, self._label_idx, sims)
        for intent, n in self.cues.hits(text).items():
            if intent in self._intents:
                boost = min(self.cfg.keyword_boost_cap, self.cfg.keyword_boost + self.cfg.keyword_boost_extra * (n - 1))
                best[self._intents.index(intent)] += boost
        order = np.argsort(-best)
        ranked = [SemanticScore(intent=self._intents[i], cosine=float(best[i]), prob=round(self.calibrate(float(best[i])), 4)) for i in order]
        return SemanticResult(ranked=ranked)
