from __future__ import annotations

from typing import Any

from app.handlers.base import HandlerContext, register
from app.models import Action, HandlerResult
from app.registry import IntentSpec


@register("create_task")
def handle(spec: IntentSpec, slots: dict[str, Any], clause: str, ctx: HandlerContext) -> HandlerResult:
    title = str(slots.get("title") or clause)
    due = str(slots.get("due") or "tomorrow 09:00")
    priority = str(slots.get("priority") or "normal")
    title = title[:1].upper() + title[1:]
    payload = {"title": title, "due": due, "priority": priority}
    return HandlerResult(
        intent=spec.name,
        output=f"Task ready to create (simulated): \"{title}\". Due {due}, priority {priority}.",
        actions=[Action(type="create_task", payload=payload)],
        data=payload,
    )
