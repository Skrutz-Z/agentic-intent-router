from __future__ import annotations

import re
from collections import Counter
from typing import Any

from app.handlers.base import HandlerContext, register
from app.models import HandlerResult
from app.registry import IntentSpec

_STOP = set(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "if",
        "of",
        "to",
        "in",
        "on",
        "for",
        "with",
        "at",
        "by",
        "from",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "it",
        "this",
        "that",
        "these",
        "those",
        "as",
        "we",
        "you",
        "i",
        "they",
        "he",
        "she",
        "our",
        "your",
        "their",
        "will",
        "would",
        "can",
        "could",
        "should",
        "may",
        "might",
        "do",
        "does",
        "did",
        "have",
        "has",
        "had",
        "not",
        "no",
        "so",
        "than",
        "then",
        "there",
        "here",
        "also",
        "just",
    ]
)


def extractive_summary(text: str, n: int) -> list[str]:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if len(s.strip()) > 3]
    if len(sentences) <= n:
        return sentences
    words = [w for w in re.findall(r"[a-z']+", text.lower()) if w not in _STOP]
    freq = Counter(words)
    scored = []
    for idx, s in enumerate(sentences):
        toks = [w for w in re.findall(r"[a-z']+", s.lower()) if w not in _STOP]
        score = sum(freq[w] for w in toks) / (len(toks) ** 0.5 or 1)
        scored.append((score + (0.5 if idx == 0 else 0), idx))
    keep = sorted(i for _, i in sorted(scored, reverse=True)[:n])
    return [sentences[i] for i in keep]


@register("summarize_text")
def handle(spec: IntentSpec, slots: dict[str, Any], clause: str, ctx: HandlerContext) -> HandlerResult:
    text = str(slots.get("text") or "")
    length = str(slots.get("length") or "3 bullet points")
    if not text:
        return HandlerResult(intent=spec.name, output="Please paste the text you'd like summarized.")
    out = ctx.generate(f"Summarize the text in {length}. Be faithful; do not add facts.", f"<<<\n{text[:6000]}\n>>>")
    method = "llm"
    if out is None:
        n = 1 if "sentence" in length else 5 if "5" in length else 3
        bullets = extractive_summary(text, n)
        out = "\n".join(f"• {b}" for b in bullets)
        method = "extractive (LLM offline)"
    return HandlerResult(intent=spec.name, output=out, data={"method": method, "body_source": out})
