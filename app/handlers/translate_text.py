from __future__ import annotations

from typing import Any

from app.handlers.base import HandlerContext, offline_review, register
from app.models import HandlerResult
from app.registry import IntentSpec


@register("translate_text")
def handle(spec: IntentSpec, slots: dict[str, Any], clause: str, ctx: HandlerContext) -> HandlerResult:
    text = str(slots.get("text") or ctx.previous_output() or "")
    target = str(slots.get("target_language") or "English")
    if not text:
        return HandlerResult(intent=spec.name, output=f"Please paste the text you'd like translated into {target}.")
    out = ctx.generate(f"Translate the text into {target}. Output only the translation.", f"<<<\n{text[:4000]}\n>>>")
    if out is None:
        return offline_review(spec, f"translate into {target}")
    return HandlerResult(intent=spec.name, output=out, data={"target_language": target, "body_source": out})
