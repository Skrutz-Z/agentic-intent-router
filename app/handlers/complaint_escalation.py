from __future__ import annotations

from typing import Any

from app.handlers.base import HandlerContext, register
from app.models import Action, HandlerResult
from app.registry import IntentSpec


@register("complaint_escalation")
def handle(spec: IntentSpec, slots: dict[str, Any], clause: str, ctx: HandlerContext) -> HandlerResult:
    issue = str(slots.get("issue") or clause)
    ref = slots.get("order_ref")
    payload = {"issue": issue[:500], "order_ref": ref, "priority": "high", "queue": "customer-care-escalations"}
    ref_txt = f" (reference {ref})" if ref else ""
    return HandlerResult(
        intent=spec.name,
        output=(
            f"I'm sorry about this{ref_txt}. I've prepared a high-priority escalation for a human agent, "
            "who will review it (including any refund) and get back to you."
        ),
        actions=[Action(type="create_escalation", payload=payload)],
        data=payload,
    )
