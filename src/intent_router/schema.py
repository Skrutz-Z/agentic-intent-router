"""Core data types shared by every stage of the router."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum


class Status(str, Enum):
    """What the router did with a message. Every response carries exactly one."""

    COMPLETED = "completed"  # action executed
    NEEDS_INFO = "needs_info"  # asked one follow-up question for missing details
    CLARIFY_INTENT = "clarify_intent"  # two intents were plausible; asked which one
    PENDING_APPROVAL = "pending_approval"  # policy requires a human to approve first
    DENIED = "denied"  # policy forbids the action
    BLOCKED = "blocked"  # input guardrail stopped the message
    OUT_OF_SCOPE = "out_of_scope"  # not something this assistant can do
    HANDOFF = "handoff"  # too many follow-ups; passed to a human agent
    CANCELLED = "cancelled"  # the user withdrew the request


@dataclass(frozen=True)
class SlotSpec:
    """A piece of information an intent needs, and how to find it in text."""

    name: str
    type: str
    required: bool = True
    prompt: str = ""
    # For enum slots: canonical value -> list of aliases.
    values: dict[str, list[str]] | None = None
    default: object = None
    pattern: str | None = None  # for text slots: regex whose group 1 is the value


@dataclass(frozen=True)
class IntentSpec:
    name: str
    label: str  # short verb phrase, e.g. "reset a password"
    description: str
    examples: tuple[str, ...]
    slots: tuple[SlotSpec, ...]
    tool: str
    risk: str = "low"

    @property
    def required_slots(self) -> list[SlotSpec]:
        return [s for s in self.slots if s.required]


@dataclass
class Response:
    status: Status
    message: str
    intent: str | None = None
    confidence: float | None = None
    slots: dict = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)
    approval_id: int | None = None
    result: dict | None = None
    policy: dict | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        return d
