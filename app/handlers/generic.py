"""Generic handler for intents added via YAML only (handler: generic)."""

from __future__ import annotations

from typing import Any

from app.handlers.base import HandlerContext, offline_review, register
from app.models import Action, HandlerResult
from app.registry import IntentSpec


@register("generic")
def handle(spec: IntentSpec, slots: dict[str, Any], clause: str, ctx: HandlerContext) -> HandlerResult:
    details = "\n".join(f"{k}: {v}" for k, v in slots.items())
    out = ctx.generate(
        f"You handle the '{spec.name}' task: {spec.description}. Respond helpfully and concisely.",
        f"<<<\n{clause}\n{details}\n>>>",
    )
    if out is None:
        return offline_review(spec, f"complete '{spec.name}'")
    actions = [Action(type=spec.name, payload=dict(slots))] if spec.side_effects else []
    return HandlerResult(intent=spec.name, output=out, actions=actions)
