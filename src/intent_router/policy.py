"""Declarative policy engine.

Rules live in YAML, not code, so compliance owners can review and change them
without touching the router. Each rule matches an intent and a list of
conditions on the extracted slots (all must hold) and has one effect:
``deny`` beats ``require_approval`` beats ``allow``. With no matching rule the
action is allowed.

Conditions never execute user-supplied code: they are a fixed set of operators.
"""

from __future__ import annotations

from dataclasses import dataclass, field

EFFECT_RANK = {"allow": 0, "require_approval": 1, "deny": 2}

_OPS = {
    "gt": lambda v, x: v is not None and v > x,
    "gte": lambda v, x: v is not None and v >= x,
    "lt": lambda v, x: v is not None and v < x,
    "lte": lambda v, x: v is not None and v <= x,
    "eq": lambda v, x: v == x,
    "neq": lambda v, x: v is not None and v != x,
    "in": lambda v, x: v in x,
    "not_in": lambda v, x: v is not None and v not in x,
    "present": lambda v, x: v is not None,
    "absent": lambda v, x: v is None,
}


@dataclass(frozen=True)
class Condition:
    slot: str
    op: str
    value: object = None

    def holds(self, slots: dict, requester: str) -> bool:
        v = slots.get(self.slot)
        if self.op == "neq_requester":
            return v is not None and str(v).lower() != requester.lower()
        if self.op not in _OPS:
            raise ValueError(f"unknown policy operator: {self.op}")
        return _OPS[self.op](v, self.value)


@dataclass(frozen=True)
class Rule:
    id: str
    intent: str  # intent name, or "*" for every intent
    effect: str
    reason: str
    when: tuple[Condition, ...] = ()
    approver_role: str | None = None

    def matches(self, intent: str, slots: dict, requester: str) -> bool:
        return self.intent in ("*", intent) and all(c.holds(slots, requester) for c in self.when)


@dataclass
class Decision:
    effect: str
    rules: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    approver_role: str | None = None

    def to_dict(self) -> dict:
        return {
            "effect": self.effect,
            "rules": self.rules,
            "reasons": self.reasons,
            "approver_role": self.approver_role,
        }


class PolicyEngine:
    def __init__(self, rules: list[Rule]):
        for r in rules:
            if r.effect not in EFFECT_RANK:
                raise ValueError(f"rule {r.id}: unknown effect {r.effect}")
            for c in r.when:
                if c.op not in _OPS and c.op != "neq_requester":
                    raise ValueError(f"rule {r.id}: unknown operator {c.op}")
        self.rules = rules

    @classmethod
    def from_dict(cls, raw: dict) -> PolicyEngine:
        rules = [
            Rule(
                id=r["id"],
                intent=r.get("intent", "*"),
                effect=r["effect"],
                reason=r["reason"],
                when=tuple(Condition(**c) for c in r.get("when", [])),
                approver_role=r.get("approver_role"),
            )
            for r in raw.get("rules", [])
        ]
        return cls(rules)

    def decide(self, intent: str, slots: dict, requester: str) -> Decision:
        matched = [r for r in self.rules if r.matches(intent, slots, requester)]
        if not matched:
            return Decision("allow")
        effect = max((r.effect for r in matched), key=EFFECT_RANK.__getitem__)
        top = [r for r in matched if r.effect == effect]
        return Decision(
            effect,
            [r.id for r in top],
            [r.reason for r in top],
            next((r.approver_role for r in top if r.approver_role), None),
        )
