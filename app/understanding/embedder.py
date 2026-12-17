"""Text embedders. MiniLM via sentence-transformers, with a deterministic hashing fallback."""

from __future__ import annotations

import hashlib
import itertools
import logging
import re
from typing import Protocol

import numpy as np

from app.config import ROOT, EmbeddingsCfg

log = logging.getLogger(__name__)


class Embedder(Protocol):
    name: str

    def encode(self, texts: list[str]) -> np.ndarray:
        """Return L2-normalized embeddings, shape (n, d)."""
        ...


class HashingEmbedder:
    """Bag of word uni/bi-grams + char trigrams hashed into a fixed space (no downloads)."""

    def __init__(self, dim: int = 4096) -> None:
        self.dim = dim
        self.name = f"hashing-{dim}"

    def _features(self, text: str) -> list[tuple[str, float]]:
        words = re.findall(r"[a-z0-9]+", text.lower())
        feats: list[tuple[str, float]] = [(f"w:{w}", 1.0) for w in words]
        feats += [(f"b:{a}_{b}", 0.7) for a, b in itertools.pairwise(words)]
        for w in words:
            padded = f"#{w}#"
            feats += [(f"c:{padded[i : i + 3]}", 0.3) for i in range(len(padded) - 2)]
        return feats

    def encode(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for feat, weight in self._features(text):
                h = int.from_bytes(hashlib.blake2b(feat.encode(), digest_size=8).digest(), "little")
                out[row, h % self.dim] += weight
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return out / norms


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str, cache_dir: str) -> None:
        from sentence_transformers import SentenceTransformer

        cache = cache_dir if cache_dir.startswith(("/", "\\")) or ":" in cache_dir else str(ROOT / cache_dir)
        self._model = SentenceTransformer(model_name, cache_folder=cache, device="cpu")
        self.name = model_name

    def encode(self, texts: list[str]) -> np.ndarray:
        vecs = self._model.encode(texts, batch_size=64, normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(vecs, dtype=np.float32)


class FastEmbedEmbedder:
    """Same all-MiniLM-L6-v2 model via ONNX Runtime (fastembed): no torch, much smaller install.
    Used for the Streamlit Community Cloud build."""

    def __init__(self, model_name: str, cache_dir: str) -> None:  # pragma: no cover - needs fastembed + model download
        from fastembed import TextEmbedding

        cache = cache_dir if cache_dir.startswith(("/", "\\")) or ":" in cache_dir else str(ROOT / cache_dir)
        self._model = TextEmbedding(model_name=model_name, cache_dir=cache)
        self.name = f"{model_name} (fastembed)"

    def encode(self, texts: list[str]) -> np.ndarray:  # pragma: no cover
        vecs = np.asarray(list(self._model.embed(texts, batch_size=64)), dtype=np.float32)
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return vecs / norms


def build_embedder(cfg: EmbeddingsCfg) -> Embedder:
    if cfg.backend == "hashing":
        return HashingEmbedder()
    if cfg.backend == "fastembed":
        return FastEmbedEmbedder(cfg.model, cfg.cache_dir)
    try:
        return SentenceTransformerEmbedder(cfg.model, cfg.cache_dir)
    except Exception as exc:
        if cfg.backend == "sentence-transformers":
            raise
        try:  # the Streamlit build ships fastembed instead of torch
            return FastEmbedEmbedder(cfg.model, cfg.cache_dir)
        except Exception as fe_exc:  # pragma: no cover
            log.info("fastembed unavailable too (%s)", type(fe_exc).__name__)
        log.warning("sentence-transformers unavailable (%s); using hashing embedder", exc)
        return HashingEmbedder()
