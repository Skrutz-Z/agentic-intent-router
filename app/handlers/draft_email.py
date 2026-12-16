from __future__ import annotations

import re
from typing import Any

from app.handlers.base import HandlerContext, register
from app.models import Action, HandlerResult
from app.registry import IntentSpec

_SEND = re.compile(r"^\s*(email|e-mail|mail|send|forward|shoot|cc)\b|\b(send|forward)\b|\b(email|mail) (it|this|that|them)\b", re.I)
_REFERS_BACK = re.compile(r"\b(it|this|that|the summary|the result|them|the translation|the notes)\b", re.I)


def _greeting(recipient: str) -> str:
    if recipient.startswith("<") or recipient == "the recipient":
        return "there" if recipient == "the recipient" else recipient
    low = recipient.lower()
    if low.startswith("my "):
        return "there"
    if low.startswith(("the ", "our ", "all ")):
        return recipient.split(" ", 1)[1].title()
    return recipient[:1].upper() + recipient[1:]


@register("draft_email")
def handle(spec: IntentSpec, slots: dict[str, Any], clause: str, ctx: HandlerContext) -> HandlerResult:
    recipient = str(slots.get("recipient") or "the recipient")
    topic = str(slots.get("topic") or "the matter discussed")
    tone = str(slots.get("tone") or "professional")
    body_source = ctx.previous_output() if _REFERS_BACK.search(clause) else None
    if body_source and topic == "the matter discussed":
        topic = "summary as requested"

    material = f"\nInclude this content:\n<<<\n{body_source[:3000]}\n>>>" if body_source else ""
    draft = ctx.generate(
        f"Write a concise {tone} work email. Start with 'Subject:' on the first line. Sign off as [Your name].",
        f"Recipient: {recipient}\nPurpose: {clause}\nTopic: {topic}{material}",
    )
    if draft is None:
        greeting = _greeting(recipient)
        body = body_source or f"I'm writing regarding {topic}. Please let me know if you have any questions."
        draft = f"Subject: {topic[:1].upper() + topic[1:]}\n\nHi {greeting},\n\n{body}\n\nBest regards,\n[Your name]"

    actions = []
    if _SEND.search(clause):
        actions.append(Action(type="send_email", payload={"to": recipient, "subject": topic, "body": draft}))
    return HandlerResult(intent=spec.name, output=draft, actions=actions, data={"recipient": recipient})
