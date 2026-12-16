"""Fast path: embedding similarity against registry examples."""

from __future__ import annotations

import math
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


class SemanticMatcher:
    def __init__(self, registry: Registry, embedder: Embedder, cfg: RoutingCfg):
        self.registry = registry
        self.embedder = embedder
        self.cfg = cfg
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
        order = np.argsort(-best)
        ranked = [
            SemanticScore(intent=self._intents[i], cosine=float(best[i]), prob=round(self.calibrate(float(best[i])), 4))
            for i in order
        ]
        return SemanticResult(ranked=ranked)
