"""Pydantic v2 schemas shared across the pipeline and the API."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

RiskLevel = Literal["low", "medium", "high"]


class Status(StrEnum):
    ANSWERED = "answered"
    NEEDS_APPROVAL = "needs_approval"
    NEEDS_CLARIFICATION = "needs_clarification"


# ---------- LLM structured output (validated) ----------


class LLMIntent(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(..., max_length=64)
    confidence: float = Field(..., ge=0.0, le=1.0)
    slots: dict[str, str] = Field(default_factory=dict)

    @field_validator("slots", mode="before")
    @classmethod
    def _stringify(cls, v: Any) -> dict[str, str]:
        if not isinstance(v, dict):
            return {}
        return {str(k): str(val) for k, val in v.items() if val not in (None, "", [], {})}


class LLMClassification(BaseModel):
    model_config = ConfigDict(extra="ignore")
    intents: list[LLMIntent] = Field(..., min_length=1, max_length=5)
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning_summary: str = Field("", max_length=600)
    risk_level: RiskLevel = "low"


# ---------- pipeline internals exposed in API ----------


class IntentPrediction(BaseModel):
    name: str
    confidence: float
    source: Literal["semantic", "llm", "combined", "fallback", "context"]
    clause: str = ""


class Action(BaseModel):
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    requires_approval: bool = True
    mock: bool = True


class HandlerResult(BaseModel):
    intent: str
    output: str
    assumptions: list[str] = Field(default_factory=list)
    actions: list[Action] = Field(default_factory=list)
    needs_review: bool = False
    review_reason: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class MissingSlot(BaseModel):
    intent: str
    slot: str
    description: str
    suggestions: list[str] = Field(default_factory=list)


class Clarification(BaseModel):
    question: str
    missing: list[MissingSlot] = Field(default_factory=list)
    options: list[str] = Field(default_factory=list)


class GuardSummary(BaseModel):
    pii_redacted: list[str] = Field(default_factory=list)
    injection_score: float = 0.0
    injection_suspected: bool = False
    injection_rules: list[str] = Field(default_factory=list)
    output_flags: list[str] = Field(default_factory=list)


class RouteRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=20000)
    conversation_id: str | None = Field(None, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")


class RouteResponse(BaseModel):
    request_id: str
    conversation_id: str
    status: Status
    message: str
    intents: list[IntentPrediction]
    confidence: float
    results: list[HandlerResult] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    clarification: Clarification | None = None
    review_id: int | None = None
    review_reasons: list[str] = Field(default_factory=list)
    route: str
    llm_online: bool
    used_llm: bool = False
    guard: GuardSummary = GuardSummary()
    latency_ms: float = 0.0


class ReviewDecision(BaseModel):
    action: Literal["approve", "edit", "reject"]
    edited_response: str | None = Field(None, max_length=20000)
    reason: str | None = Field(None, max_length=1000)


class ReviewFeedback(BaseModel):
    label: Literal["up", "down"]
    corrected_intent: str | None = Field(None, max_length=64)
