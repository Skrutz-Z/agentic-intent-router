"""Thin httpx adapter for the Anthropic Messages API."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.providers.base import (
    ChatMessage,
    ChatResult,
    ErrorKind,
    LLMProvider,
    ModelInfo,
    ProviderError,
    StreamChunk,
    Usage,
    aread_error,
    merge_roles,
    parse_json,
    raise_for_status,
    split_system,
    sse_events,
    transport_error,
)

API_VERSION = "2023-06-01"


class AnthropicProvider(LLMProvider):
    id = "anthropic"

    def headers(self) -> dict[str, str]:
        return {"x-api-key": self.api_key or "", "anthropic-version": API_VERSION, "content-type": "application/json"}

    def _body(self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float | None) -> dict[str, Any]:
        system, rest = split_system(messages)
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [{"role": m.role, "content": m.content} for m in merge_roles(rest)],
        }
        if system:
            body["system"] = system
        if temperature is not None:
            body["temperature"] = temperature
        return body

    def list_models(self) -> list[ModelInfo]:
        out: list[ModelInfo] = []
        params: dict[str, Any] = {"limit": 1000}
        try:
            with self._client() as c:
                for _ in range(10):  # paginate defensively
                    r = c.get(f"{self.base_url}/models", headers=self.headers(), params=params)
                    raise_for_status(r)
                    d = parse_json(r)
                    out += [ModelInfo(id=m["id"], label=m.get("display_name") or m["id"]) for m in d.get("data", []) if m.get("id")]
                    if not d.get("has_more") or not d.get("last_id"):
                        break
                    params["after_id"] = d["last_id"]
        except httpx.HTTPError as exc:
            raise transport_error(exc) from None
        return out

    def chat(self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float | None = None, json_mode: bool = False) -> ChatResult:
        # No JSON mode flag here; callers ask for JSON in the prompt and parse defensively.
        try:
            with self._client() as c:
                r = c.post(f"{self.base_url}/messages", headers=self.headers(), json=self._body(messages, model, max_tokens, temperature))
        except httpx.HTTPError as exc:
            raise transport_error(exc) from None
        raise_for_status(r)
        d = parse_json(r)
        text = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
        u = d.get("usage") or {}
        return ChatResult(text=text, usage=Usage(int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0)))

    async def stream(self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float | None = None) -> AsyncIterator[StreamChunk]:
        body = self._body(messages, model, max_tokens, temperature) | {"stream": True}
        try:
            async with self._aclient() as c, c.stream("POST", f"{self.base_url}/messages", headers=self.headers(), json=body) as r:
                await aread_error(r)
                async for event, data in sse_events(r):
                    try:
                        d = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    kind = d.get("type", event)
                    if kind == "content_block_delta":
                        delta = d.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            yield StreamChunk(text=delta["text"])
                    elif kind == "message_start":
                        u = (d.get("message") or {}).get("usage") or {}
                        yield StreamChunk(usage=Usage(int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0)))
                    elif kind == "message_delta":
                        u = d.get("usage") or {}
                        if u.get("output_tokens"):
                            yield StreamChunk(usage=Usage(0, int(u["output_tokens"])))
                    elif kind == "error":
                        err = d.get("error") or {}
                        etype = str(err.get("type", ""))
                        k = (
                            ErrorKind.UPSTREAM
                            if etype in ("overloaded_error", "api_error")
                            else ErrorKind.RATE_LIMIT
                            if etype == "rate_limit_error"
                            else ErrorKind.BAD_REQUEST
                        )
                        raise ProviderError(k, str(err.get("message", etype)))
                    elif kind == "message_stop":
                        break
        except httpx.HTTPError as exc:
            raise transport_error(exc) from None
