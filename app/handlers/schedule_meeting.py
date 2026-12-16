from __future__ import annotations

from typing import Any

from app.handlers.base import HandlerContext, register
from app.models import Action, HandlerResult
from app.registry import IntentSpec


@register("schedule_meeting")
def handle(spec: IntentSpec, slots: dict[str, Any], clause: str, ctx: HandlerContext) -> HandlerResult:
    attendees = str(slots.get("attendees") or "TBD")
    when = str(slots.get("when") or "next business day 10:00")
    duration = str(slots.get("duration") or "30 minutes")
    topic = str(slots.get("topic") or "sync")
    payload = {"attendees": attendees, "when": when, "duration": duration, "topic": topic}
    return HandlerResult(
        intent=spec.name,
        output=f"Meeting ready to book (simulated): {topic} with {attendees}, {when}, {duration}.",
        actions=[Action(type="create_calendar_event", payload=payload)],
        data=payload,
    )
