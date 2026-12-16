from __future__ import annotations

import re
from typing import Any

from app.handlers.base import HandlerContext, register
from app.models import HandlerResult
from app.registry import IntentSpec

_CANNED = [
    (re.compile(r"\b(thanks|thank you|thx|ty|cheers|appreciate)\b", re.I), "You're welcome! Anything else I can help with?"),
    (re.compile(r"\b(bye|goodbye|see you|later|cya)\b", re.I), "Bye for now! Come back any time."),
    (re.compile(r"\bjoke\b", re.I), "Why did the spreadsheet go to therapy? It had too many unresolved cells."),
    (re.compile(r"\bhow are you\b", re.I), "Doing well, thanks! What can I help you with today?"),
    (re.compile(r"\b(awesome|great|love you|you rock|good job)\b", re.I), "Thank you! Happy to help."),
    (re.compile(r"\b(hi|hello|hey|good (morning|afternoon|evening)|yo|hiya)\b", re.I), None),
]

CAPABILITIES = (
    "summarize text, draft or send emails, answer questions, create tasks/reminders, look up orders/tickets/stock, "
    "translate, extract details, handle complaints, and schedule meetings"
)


@register("general_chat")
def handle(spec: IntentSpec, slots: dict[str, Any], clause: str, ctx: HandlerContext) -> HandlerResult:
    for rx, reply in _CANNED:
        if rx.search(clause):
            return HandlerResult(intent=spec.name, output=reply or f"Hello! I can {CAPABILITIES}. What do you need?")
    out = ctx.generate("You are a friendly, brief workplace assistant. Reply in one or two sentences.", f"<<<\n{clause}\n>>>")
    return HandlerResult(intent=spec.name, output=out or f"Happy to chat! I can also {CAPABILITIES}.")
