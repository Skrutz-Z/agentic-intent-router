"""Thin httpx adapter for the OpenAI Chat Completions wire format.

Used for OpenAI, Mistral, Groq, OpenRouter, Ollama (/v1) and any custom OpenAI-compatible endpoint.
"""

from __future__ import annotations

import json
import re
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
    parse_json,
    raise_for_status,
    sse_events,
    transport_error,
)

# Model ids that are clearly not chat models (embeddings, speech, images, moderation, legacy completions).
_NON_CHAT = re.compile(
    r"embed|whisper|tts|dall-e|moderation|davinci|babbage|transcribe|realtime|audio|image|search|guard|computer-use|sora|"
    r"distil-whisper|playai|ocr",
    re.I,
)


def _usage(d: dict[str, Any] | None) -> Usage | None:
    if not d:
        return None
    return Usage(int(d.get("prompt_tokens") or 0), int(d.get("completion_tokens") or 0))


def _per_million(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f * 1_000_000, 4) if f >= 0 else None


class OpenAICompatProvider(LLMProvider):
    id = "openai_compat"

    def __init__(self, api_key: str | None, base_url: str, provider_id: str = "openai", app_name: str = "", **kw: Any) -> None:
        super().__init__(api_key, base_url, **kw)
        self.id = provider_id
        self.app_name = app_name

    def headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        if self.id == "openrouter" and self.app_name:
            h["X-Title"] = self.app_name
        return h

    # OpenAI's newer models only accept max_completion_tokens; the other providers use max_tokens.
    def _body(self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float | None) -> dict[str, Any]:
        body: dict[str, Any] = {"model": model, "messages": [{"role": m.role, "content": m.content} for m in messages]}
        body["max_completion_tokens" if self.id == "openai" else "max_tokens"] = max_tokens
        if temperature is not None and self.id != "openai":
            body["temperature"] = temperature
        return body

    def list_models(self) -> list[ModelInfo]:
        try:
            with self._client() as c:
                r = c.get(f"{self.base_url}/models", headers=self.headers())
        except httpx.HTTPError as exc:
            raise transport_error(exc) from None
        raise_for_status(r)
        try:
            data = parse_json(r).get("data", [])
        except (json.JSONDecodeError, AttributeError):
            raise ProviderError(ErrorKind.BAD_REQUEST, "model list was not JSON") from None
        out: list[ModelInfo] = []
        for m in data:
            mid = str(m.get("id", ""))
            if not mid or _NON_CHAT.search(mid):
                continue
            caps = m.get("capabilities")
            if isinstance(caps, dict) and caps.get("completion_chat") is False:  # Mistral
                continue
            pricing = m.get("pricing") or {}
            out.append(
                ModelInfo(
                    id=mid,
                    label=str(m.get("name") or mid),
                    context_length=m.get("context_length") or m.get("max_context_length") or m.get("context_window"),
                    input_price=_per_million(pricing.get("prompt")) if pricing else None,
                    output_price=_per_million(pricing.get("completion")) if pricing else None,
                )
            )
        return sorted(out, key=lambda x: x.id)

    def chat(self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float | None = None, json_mode: bool = False) -> ChatResult:
        body = self._body(messages, model, max_tokens, temperature)
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            with self._client() as c:
                r = c.post(f"{self.base_url}/chat/completions", headers=self.headers(), json=body)
                if json_mode and r.status_code == 400 and "response_format" in r.text:
                    body.pop("response_format")  # model without JSON mode: the prompt still asks for JSON
                    r = c.post(f"{self.base_url}/chat/completions", headers=self.headers(), json=body)
        except httpx.HTTPError as exc:
            raise transport_error(exc) from None
        raise_for_status(r)
        d = parse_json(r)
        choices = d.get("choices") or [{}]
        text = (choices[0].get("message") or {}).get("content") or ""
        return ChatResult(text=text, usage=_usage(d.get("usage")) or Usage())

    async def stream(self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float | None = None) -> AsyncIterator[StreamChunk]:
        body = self._body(messages, model, max_tokens, temperature) | {"stream": True, "stream_options": {"include_usage": True}}
        try:
            async with self._aclient() as c:
                for attempt in (1, 2):
                    async with c.stream("POST", f"{self.base_url}/chat/completions", headers=self.headers(), json=body) as r:
                        if r.status_code == 400 and attempt == 1:
                            await r.aread()
                            if "stream_options" in r.text:  # endpoint without usage-in-stream support
                                body.pop("stream_options")
                                continue
                        await aread_error(r)
                        async for _event, data in sse_events(r):
                            if data.strip() == "[DONE]":
                                break
                            try:
                                d = json.loads(data)
                            except json.JSONDecodeError:
                                continue
                            if "error" in d:
                                err = d["error"]
                                raise ProviderError(ErrorKind.UPSTREAM, str(err.get("message", err)) if isinstance(err, dict) else str(err))
                            for ch in d.get("choices") or []:
                                delta = (ch.get("delta") or {}).get("content")
                                if delta:
                                    yield StreamChunk(text=delta)
                            u = _usage(d.get("usage"))
                            if u:
                                yield StreamChunk(usage=u)
                        return
        except httpx.HTTPError as exc:
            raise transport_error(exc) from None
