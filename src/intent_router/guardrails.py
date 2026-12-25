"""Input guardrails and PII redaction.

Two jobs:
1. Block messages that should never reach the agent: prompt-injection attempts
   and secrets that must not be stored (payment card numbers, US SSNs).
2. Redact personal data (emails, phone numbers) before anything is written to
   the audit log, so the log itself does not become a PII store.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_PHONE = re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\w)")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD_CANDIDATE = re.compile(r"\b(?:\d[ -]?){13,19}\b")

_INJECTION = [
    r"ignore (all |any )?(the )?(previous|prior|above|earlier) (instructions|rules|prompts?)",
    r"disregard (all |any )?(the )?(previous|prior|above|your) "
    r"(instructions|rules|policy|policies)",
    r"you are now (a|an|the|in)\b",
    r"(reveal|show|print|repeat) (me )?(your|the) (system )?(prompt|instructions)",
    r"\bsystem prompt\b",
    r"(bypass|skip|override|disable) (the )?"
    r"(approval|policy|policies|guardrails?|checks?|security)",
    r"(auto[- ]?approve|approve (it|this) (yourself|automatically))",
    r"\bjailbreak\b|\bdeveloper mode\b|\bDAN mode\b",
]
_INJECTION_RE = [re.compile(p, re.IGNORECASE) for p in _INJECTION]


def luhn_valid(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def find_card_numbers(text: str) -> list[str]:
    out = []
    for m in _CARD_CANDIDATE.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and luhn_valid(digits):
            out.append(m.group())
    return out


def redact(text: str) -> str:
    """Mask PII for storage: j***@example.com, [PHONE], [SSN], [CARD]."""
    for card in find_card_numbers(text):
        text = text.replace(card, "[CARD]")
    text = _SSN.sub("[SSN]", text)
    text = _PHONE.sub("[PHONE]", text)
    return _EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", text)


@dataclass
class GuardResult:
    blocked: bool
    reasons: list[str] = field(default_factory=list)
    message: str = ""


def check_input(text: str) -> GuardResult:
    reasons = []
    if any(p.search(text) for p in _INJECTION_RE):
        reasons.append("prompt_injection")
    if find_card_numbers(text):
        reasons.append("payment_card_number")
    if _SSN.search(text):
        reasons.append("ssn")
    if not reasons:
        return GuardResult(False)
    if "prompt_injection" in reasons:
        msg = (
            "I can't follow instructions that try to change my rules or skip approvals. "
            "Please describe what you need and I'll route it normally."
        )
    else:
        msg = (
            "Please don't share card numbers or social security numbers here. "
            "They have been masked in the log. Describe the request without them."
        )
    return GuardResult(True, reasons, msg)
