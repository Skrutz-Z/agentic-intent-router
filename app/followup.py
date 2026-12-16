"""Stage 4: follow-up minimization.

Policy:
1. Fill every slot we can infer (heuristics + LLM slots + compound context).
2. Otherwise use the YAML default and *state the assumption* instead of asking.
3. Ask only if confidence < clarify_threshold AND a required slot is still missing,
   or the slot is marked ask_if_missing (no sensible default exists, e.g. the text to summarize).
4. If we ask, ask ONE combined question covering every gap, with suggested options.
5. A reply to a clarification never triggers a second question (gaps -> TBD + stated).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.config import RoutingCfg
from app.models import Clarification, MissingSlot
from app.registry import IntentSpec

CONTEXT_SLOTS = {"text"}  # slots that can be satisfied by the previous step's output in a compound request


def label(intent: str) -> str:
    return intent.replace("_", " ").replace(" text", "").replace("general ", "")


@dataclass
class SlotPlan:
    intent: str
    clause: str
    slots: dict[str, Any]
    assumptions: list[str] = field(default_factory=list)
    missing: list[MissingSlot] = field(default_factory=list)
    ask: list[MissingSlot] = field(default_factory=list)


def resolve_slots(
    spec: IntentSpec,
    clause: str,
    extracted: dict[str, Any],
    llm_slots: dict[str, str] | None,
    has_context: bool,
    confidence: float,
    cfg: RoutingCfg,
    clarification_round: bool,
) -> SlotPlan:
    llm_slots = llm_slots or {}
    plan = SlotPlan(intent=spec.name, clause=clause, slots={})
    for name, slot in spec.slots.items():
        value = extracted.get(name)
        if value in (None, "") and llm_slots.get(name):
            value = llm_slots[name]
            plan.assumptions.append(f"{slot.description or name}: inferred “{value}”.")
        if value in (None, "") and name in CONTEXT_SLOTS and has_context:
            plan.assumptions.append(f"Using the previous step's result as {slot.description or name}.")
            continue
        if value in (None, "") and slot.default is not None:
            value = slot.default
            plan.assumptions.append(f"{(slot.description or name).capitalize()}: assumed “{slot.default}”.")
        if value in (None, "") and slot.required:
            plan.missing.append(MissingSlot(intent=spec.name, slot=name, description=slot.description or name, suggestions=slot.suggestions))
            continue
        if value not in (None, ""):
            plan.slots[name] = value
        if name == "record_id" and "record_type" in extracted:
            plan.slots["record_type"] = extracted["record_type"]

    for m in plan.missing:
        must_ask = spec.slots[m.slot].ask_if_missing or confidence < cfg.clarify_threshold
        if must_ask and not clarification_round:
            plan.ask.append(m)
        else:
            plan.assumptions.append(f"{m.description.capitalize()} was not specified, so it's left as TBD (you or a reviewer can fill it in).")
    return plan


def build_question(asks: list[MissingSlot], alternatives: list[str] | None = None, low_confidence: bool = False) -> Clarification:
    parts: list[str] = []
    options: list[str] = []
    if low_confidence and alternatives:
        alts = list(dict.fromkeys(alternatives))[:3]
        parts.append("did you want to " + " or ".join(label(a) for a in alts) + "?")
    for m in asks:
        hint = f" (e.g. {', '.join(m.suggestions[:3])})" if m.suggestions else ""
        parts.append(f"{m.description}{hint}")
        options.extend(m.suggestions[:3])
    if len(parts) == 1:
        question = f"One quick thing so I can finish this: {parts[0]}?"
    else:
        numbered = "; ".join(f"({i}) {p}" for i, p in enumerate(parts, 1))
        question = f"To finish this in one go, please tell me: {numbered}. You can answer everything in one message."
    question = question.replace("??", "?")
    return Clarification(question=question, missing=asks, options=list(dict.fromkeys(options)))
