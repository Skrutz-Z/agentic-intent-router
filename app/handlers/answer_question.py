from __future__ import annotations

from typing import Any

from app.handlers.base import HandlerContext, offline_review, register
from app.models import HandlerResult
from app.registry import IntentSpec


@register("answer_question")
def handle(spec: IntentSpec, slots: dict[str, Any], clause: str, ctx: HandlerContext) -> HandlerResult:
    question = str(slots.get("question") or clause)
    out = ctx.generate(
        "Answer the workplace question concisely (max ~120 words). If unsure, say so and suggest who to ask. "
        "Do not invent company-specific policies.",
        f"<<<\n{question}\n>>>",
    )
    if out is None:
        return offline_review(spec, "answer this question")
    return HandlerResult(intent=spec.name, output=out, assumptions=["General guidance only; check company policy for specifics."])
