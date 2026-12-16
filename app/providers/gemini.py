"""Thin httpx adapter for the Google Gemini API (generativelanguage v1beta).

The key travels in the x-goog-api-key header, never in the URL, so it cannot leak through access logs.
"""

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


def _usage(d: dict[str, Any]) -> Usage | None:
    u = d.get("usageMetadata")
    if not u:
        return None
    return Usage(int(u.get("promptTokenCount") or 0), int(u.get("candidatesTokenCount") or 0) + int(u.get("thoughtsTokenCount") or 0))


def _text(d: dict[str, Any]) -> str:
    out = []
    for cand in d.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            if part.get("text") and not part.get("thought"):
                out.append(part["text"])
    return "".join(out)


def _blocked(d: dict[str, Any]) -> str | None:
    fb = d.get("promptFeedback") or {}
    if fb.get("blockReason"):
        return f"prompt blocked by provider safety filter ({fb['blockReason']})"
    return None


class GeminiProvider(LLMProvider):
    id = "gemini"

    def headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self.api_key or "", "Content-Type": "application/json"}

    @staticmethod
    def _model_path(model: str) -> str:
        return model if model.startswith("models/") else f"models/{model}"

    def _body(self, messages: list[ChatMessage], max_tokens: int, temperature: float | None, json_mode: bool = False) -> dict[str, Any]:
        system, rest = split_system(messages)
        contents = [{"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]} for m in merge_roles(rest)]
        gen: dict[str, Any] = {"maxOutputTokens": max_tokens}
        if temperature is not None:
            gen["temperature"] = temperature
        if json_mode:
            gen["responseMimeType"] = "application/json"
        body: dict[str, Any] = {"contents": contents, "generationConfig": gen}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        return body

    def list_models(self) -> list[ModelInfo]:
        out: list[ModelInfo] = []
        params: dict[str, Any] = {"pageSize": 1000}
        try:
            with self._client() as c:
                for _ in range(10):
                    r = c.get(f"{self.base_url}/models", headers=self.headers(), params=params)
                    raise_for_status(r)
                    d = parse_json(r)
                    for m in d.get("models", []):
                        if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                            continue
                        mid = str(m.get("name", "")).removeprefix("models/")
                        if mid and "embedding" not in mid and "aqa" not in mid:
                            out.append(ModelInfo(id=mid, label=m.get("displayName") or mid, context_length=m.get("inputTokenLimit")))
                    if not d.get("nextPageToken"):
                        break
                    params["pageToken"] = d["nextPageToken"]
        except httpx.HTTPError as exc:
            raise transport_error(exc) from None
        return sorted(out, key=lambda x: x.id)

    def chat(self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float | None = None, json_mode: bool = False) -> ChatResult:
        url = f"{self.base_url}/{self._model_path(model)}:generateContent"
        try:
            with self._client() as c:
                r = c.post(url, headers=self.headers(), json=self._body(messages, max_tokens, temperature, json_mode))
        except httpx.HTTPError as exc:
            raise transport_error(exc) from None
        raise_for_status(r)
        d = parse_json(r)
        if blocked := _blocked(d):
            raise ProviderError(ErrorKind.BAD_REQUEST, blocked)
        return ChatResult(text=_text(d), usage=_usage(d) or Usage())

    async def stream(self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float | None = None) -> AsyncIterator[StreamChunk]:
        url = f"{self.base_url}/{self._model_path(model)}:streamGenerateContent"
        try:
            async with (
                self._aclient() as c,
                c.stream("POST", url, params={"alt": "sse"}, headers=self.headers(), json=self._body(messages, max_tokens, temperature)) as r,
            ):
                await aread_error(r)
                async for _event, data in sse_events(r):
                    try:
                        d = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if "error" in d:
                        raise ProviderError(ErrorKind.UPSTREAM, str((d["error"] or {}).get("message", "stream error")))
                    if blocked := _blocked(d):
                        raise ProviderError(ErrorKind.BAD_REQUEST, blocked)
                    if t := _text(d):
                        yield StreamChunk(text=t)
                    if u := _usage(d):
                        yield StreamChunk(usage=u)
        except httpx.HTTPError as exc:
            raise transport_error(exc) from None
