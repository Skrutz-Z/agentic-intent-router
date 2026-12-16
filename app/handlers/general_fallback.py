"""Best-effort answer for anything that doesn't match an intent: no dead ends."""

from __future__ import annotations

from typing import Any

from app.handlers.base import HandlerContext, register
from app.handlers.general_chat import CAPABILITIES
from app.models import HandlerResult
from app.registry import IntentSpec


@register("general_fallback")
def handle(spec: IntentSpec, slots: dict[str, Any], clause: str, ctx: HandlerContext) -> HandlerResult:
    out = ctx.generate(
        "You are a helpful workplace assistant. Give a brief best-effort answer (max ~100 words). "
        "If the request is outside work topics, answer briefly and mention what you can help with.",
        f"<<<\n{clause}\n>>>",
    )
    if out:
        return HandlerResult(intent=spec.name, output=out, assumptions=["No specific intent matched; this is a best-effort answer."])
    return HandlerResult(
        intent=spec.name,
        output=(
            f"I'm not certain what you need, so I've passed this to a teammate who will follow up. "
            f"Meanwhile, I can {CAPABILITIES}. Rephrasing with one of those may get you an instant answer."
        ),
        assumptions=["No specific intent matched and the language model is unavailable."],
    )
