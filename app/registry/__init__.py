"""Intent registry loaded from YAML. New intents need only a YAML edit."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator


class SlotSpec(BaseModel):
    required: bool = False
    default: Any = None
    ask_if_missing: bool = False
    description: str = ""
    suggestions: list[str] = Field(default_factory=list)


class IntentSpec(BaseModel):
    name: str = Field(..., pattern=r"^[a-z][a-z0-9_]*$")
    description: str
    risk_level: Literal["low", "medium", "high"] = "low"
    side_effects: bool = False
    handler: str = "generic"
    examples: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)  # lexical cues (typo-tolerant), boost the embedding score
    slots: dict[str, SlotSpec] = Field(default_factory=dict)
    fallback: bool = False
    # v2 chat: "tool" = the handler's deterministic result is passed to the chat model as FACTS;
    # "generate" = the chat model writes the answer itself (the handler still proposes any actions).
    chat_mode: Literal["tool", "generate"] = "generate"
    chat_prompt: str = ""  # intent-specific instructions added to the system prompt


class RegistryFile(BaseModel):
    intents: list[IntentSpec]

    @model_validator(mode="after")
    def _validate(self) -> RegistryFile:
        names = [i.name for i in self.intents]
        if len(names) != len(set(names)):
            raise ValueError("duplicate intent names in registry")
        fallbacks = [i for i in self.intents if i.fallback]
        if len(fallbacks) != 1:
            raise ValueError("registry must define exactly one fallback intent")
        for i in self.intents:
            if not i.fallback and not i.examples:
                raise ValueError(f"intent {i.name} needs at least one example")
        return self


class Registry:
    def __init__(self, intents: list[IntentSpec]) -> None:
        self._intents = {i.name: i for i in intents}
        self.fallback = next(i.name for i in intents if i.fallback)

    @classmethod
    def load(cls, path: str | Path, known_handlers: set[str] | None = None) -> Registry:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        parsed = RegistryFile.model_validate(data)
        if known_handlers is not None:
            unknown = {i.handler for i in parsed.intents} - known_handlers
            if unknown:
                raise ValueError(f"unknown handler(s) in registry: {sorted(unknown)}")
        return cls(parsed.intents)

    @property
    def names(self) -> list[str]:
        return list(self._intents)

    def get(self, name: str) -> IntentSpec:
        return self._intents[name]

    def __contains__(self, name: object) -> bool:
        return name in self._intents

    def routable(self) -> list[IntentSpec]:
        return [i for i in self._intents.values() if not i.fallback]

    def all(self) -> list[IntentSpec]:
        return list(self._intents.values())
