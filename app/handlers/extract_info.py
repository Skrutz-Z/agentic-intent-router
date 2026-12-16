from __future__ import annotations

import re
from typing import Any

from app.handlers.base import HandlerContext, register
from app.models import HandlerResult
from app.registry import IntentSpec

_MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
_DATE = re.compile(
    rf"\b(?:\d{{1,2}}[/\-.]\d{{1,2}}[/\-.]\d{{2,4}}|\d{{4}}-\d{{2}}-\d{{2}}|{_MONTHS}\.? \d{{1,2}}(?:st|nd|rd|th)?(?:,? \d{{4}})?|"
    rf"\d{{1,2}}(?:st|nd|rd|th)? {_MONTHS}(?:,? \d{{4}})?|(?:next |this )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    rf"tomorrow|today|end of (?:the )?(?:week|month|quarter)|eod|q[1-4](?: \d{{4}})?)\b",
    re.I,
)
_AMOUNT = re.compile(
    r"(?:[$€£₹]\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:k|m|bn|million|billion))?|\b\d[\d,]*(?:\.\d+)?\s?(?:usd|eur|gbp|inr|dollars|euros)\b)", re.I
)
_ACTION = re.compile(
    r"\b(will|to do|todo|action|need(?:s)? to|must|should|please|follow up|assigned|owner|by (?:mon|tue|wed|thu|fri|eod|end|next|\d))", re.I
)
_DECISION = re.compile(r"\b(decided|agreed|approved|resolved|concluded|signed off)\b", re.I)
_PLACEHOLDER = re.compile(r"<(EMAIL_ADDRESS|PHONE_NUMBER|[A-Z_]+)>")


def _sentences(text: str) -> list[str]:
    return [s.strip(" -•*\t") for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip(" -•*\t")]


def extract(text: str, fields: str) -> dict[str, list[str]]:
    sents = _sentences(text)
    out: dict[str, list[str]] = {
        "dates": list(dict.fromkeys(m.group(0) for m in _DATE.finditer(text))),
        "amounts": list(dict.fromkeys(m.group(0) for m in _AMOUNT.finditer(text))),
        "action items": [s for s in sents if _ACTION.search(s)],
        "decisions": [s for s in sents if _DECISION.search(s)],
        "contacts (redacted)": list(dict.fromkeys(m.group(0) for m in _PLACEHOLDER.finditer(text))),
    }
    wanted = fields.lower()
    if wanted and not any(k.split()[0].rstrip("s") in wanted for k in out):
        return out
    keep = {k: v for k, v in out.items() if k.split()[0].rstrip("s") in wanted or (k == "dates" and "deadline" in wanted)}
    return keep or out


@register("extract_info")
def handle(spec: IntentSpec, slots: dict[str, Any], clause: str, ctx: HandlerContext) -> HandlerResult:
    text = str(slots.get("text") or ctx.previous_output() or "")
    fields = str(slots.get("fields") or "dates, amounts, action items, decisions, contacts")
    if not text:
        return HandlerResult(intent=spec.name, output="Please paste the text you'd like me to extract information from.")
    found = extract(text, fields)
    lines = []
    for key, vals in found.items():
        lines.append(f"{key.capitalize()}: " + ("; ".join(vals) if vals else "none found"))
    return HandlerResult(intent=spec.name, output="\n".join(lines), data={"extracted": found})
