"""Split a message into instruction vs. pasted payload, and compound instructions into clauses."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

VERBS = (
    "email|e-mail|mail|send|forward|cc|draft|write|compose|reply|message|ping|text|"
    "summari[sz]e|sum up|recap|condense|translate|convert|"
    "remind|create|add|make|set|put|note|log|open|file|"
    "schedule|book|arrange|organi[sz]e|set up|move|reschedule|"
    "look up|lookup|check|find|pull|get|show|tell|"
    "extract|list|parse|escalate|explain|answer"
)
_VERB_START = re.compile(rf"^\s*(?:please\s+|pls\s+|plz\s+|also\s+|then\s+|and\s+)*(?:{VERBS})\b", re.I)
_SPLIT = re.compile(
    rf"\s*(?:;|\band then\b|,?\s*then\b|\band also\b|\bafter that\b|\bafterwards\b|\bplus\b|"
    rf"(?:,\s*|\s+)(?:and|&)\s+(?=(?:please\s+)?(?:{VERBS})\b)|\.\s+(?=(?:please\s+)?(?:{VERBS})\b))\s*",
    re.I,
)
_TRAILING = re.compile(rf"(?:^|(?<=[.!?\n]))\s*((?:then|and then|and|also|after that|please|pls)?\s*(?:{VERBS})\b[^.!?\n]{{0,100}}[.!?]?)\s*$", re.I)


@dataclass
class Segmented:
    instruction: str
    payload: str | None
    clauses: list[str] = field(default_factory=list)
    full_text: str = ""


def _split_payload(text: str) -> tuple[str, str | None]:
    stripped = text.strip()
    # 1) newline: short first line = instruction, rest = payload
    if "\n" in stripped:
        first, rest = stripped.split("\n", 1)
        if len(first) <= 200 and len(rest.strip()) >= 20:
            return first.strip(), rest.strip()
        # instruction on the last line after a long pasted block
        head, last = stripped.rsplit("\n", 1)
        if len(last) <= 160 and _VERB_START.search(last) and len(head.strip()) >= 20:
            return last.strip(), head.strip()
    # 2) "instruction: payload" (not a clock time like 3:30)
    m = re.search(r"(?<=[A-Za-z\)\"'])\s*:\s+", stripped[:160])
    if m and len(stripped) - m.end() >= 25:
        return stripped[: m.start()].strip(), stripped[m.end() :].strip()
    # 3) quoted payload
    q = re.search(r"[\"“']([^\"”']{15,})[\"”']", stripped)
    if q:
        instr = (stripped[: q.start()] + " this " + stripped[q.end() :]).strip()
        return re.sub(r"\s+", " ", instr), q.group(1).strip()
    return stripped, None


def _move_trailing_instruction(instruction: str, payload: str | None) -> tuple[str, str | None]:
    if not payload:
        return instruction, payload
    m = _TRAILING.search(payload)
    if m and len(m.group(1)) < len(payload) * 0.8 and re.match(r"\s*(then|and|also|after that|please|pls)\b", m.group(1), re.I):
        tail = m.group(1).strip()
        payload = payload[: m.start(1)].strip()
        instruction = f"{instruction} and {tail}" if instruction else tail
    return instruction, payload or None


def split_clauses(instruction: str) -> list[str]:
    parts = [p.strip(" ,.") for p in _SPLIT.split(instruction) if p and p.strip(" ,.")]
    clauses: list[str] = []
    for p in parts:
        if clauses and len(p.split()) < 2:
            clauses[-1] = f"{clauses[-1]} {p}"
        else:
            clauses.append(p)
    return clauses or [instruction]


def segment(text: str) -> Segmented:
    instruction, payload = _split_payload(text)
    instruction, payload = _move_trailing_instruction(instruction, payload)
    return Segmented(instruction=instruction, payload=payload, clauses=split_clauses(instruction), full_text=text)
