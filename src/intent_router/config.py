"""Load intents and policies from YAML."""

from __future__ import annotations

from pathlib import Path

import yaml

from .policy import PolicyEngine
from .schema import IntentSpec, SlotSpec

CONFIG_DIR = Path(__file__).parent / "configs"
_SLOT_TYPES = {
    "date",
    "time",
    "duration_minutes",
    "duration_days",
    "amount",
    "count",
    "email",
    "ticket_id",
    "enum",
    "text",
}


def parse_intents(raw: dict) -> tuple[list[IntentSpec], list[str]]:
    intents = []
    for i in raw["intents"]:
        slots = []
        for s in i.get("slots", []):
            if s["type"] not in _SLOT_TYPES:
                raise ValueError(f"{i['name']}.{s['name']}: unknown slot type {s['type']}")
            if s["type"] == "enum" and not s.get("values"):
                raise ValueError(f"{i['name']}.{s['name']}: enum slot needs values")
            if s.get("required", True) and not s.get("prompt"):
                raise ValueError(f"{i['name']}.{s['name']}: required slot needs a prompt")
            slots.append(SlotSpec(**s))
        intents.append(
            IntentSpec(
                name=i["name"],
                label=i["label"],
                description=i["description"],
                examples=tuple(i["examples"]),
                slots=tuple(slots),
                tool=i["tool"],
                risk=i.get("risk", "low"),
            )
        )
    names = [i.name for i in intents]
    if len(names) != len(set(names)):
        raise ValueError("duplicate intent names")
    return intents, list(raw.get("out_of_scope", []))


def load_intents(path: str | Path | None = None) -> tuple[list[IntentSpec], list[str]]:
    path = Path(path) if path else CONFIG_DIR / "intents.yaml"
    return parse_intents(yaml.safe_load(path.read_text(encoding="utf-8")))


def load_policy(path: str | Path | None = None) -> PolicyEngine:
    path = Path(path) if path else CONFIG_DIR / "policies.yaml"
    return PolicyEngine.from_dict(yaml.safe_load(path.read_text(encoding="utf-8")))
