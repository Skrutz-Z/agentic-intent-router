"""Request/response schemas for the v2 chat API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=40000)
    intents: list[str] = Field(default_factory=list, max_length=5)  # what the router understood (assistant turns)


class ChatRequest(BaseModel):
    messages: list[ChatTurn] = Field(..., min_length=1, max_length=200)
    conversation_id: str | None = Field(None, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")
    provider: str = Field(..., max_length=32, pattern=r"^[a-z_]+$")
    model: str = Field(..., min_length=1, max_length=200)
    router_model: str | None = Field(None, max_length=200)
    base_url: str | None = Field(None, max_length=500)
    redact_pii: bool = True
    max_tokens: int | None = Field(None, ge=16, le=200000)
    temperature: float | None = Field(None, ge=0, le=2)


class ModelsRequest(BaseModel):
    base_url: str | None = Field(None, max_length=500)


class TestKeyRequest(BaseModel):
    base_url: str | None = Field(None, max_length=500)
    model: str | None = Field(None, max_length=200)
