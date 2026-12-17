"""Front-end-neutral chat operations, shared by the FastAPI routes and the Streamlit app.

Keys are passed in per call, used inside `secret_scope` (so the log scrubber knows them), and never
stored, logged or returned.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from typing import Any

from app.chat.models import ChatRequest
from app.chat.orchestrator import ChatOrchestrator
from app.providers import ErrorKind, LLMProvider, ProviderError, build_provider
from app.providers.base import ChatMessage, ModelInfo
from app.providers.secrets import secret_scope

Prices = dict[str, tuple[float | None, float | None]]


def provider_for(container: Any, provider_id: str, key: str | None, base_url: str | None) -> LLMProvider:
    conf = container.settings.config
    p = conf.providers
    return build_provider(
        provider_id,
        key,
        base_url=base_url,
        enabled=p.enabled,
        mock_enabled=p.enable_mock_provider,
        allow_private=p.allow_private_endpoints,
        ollama_base_url=container.settings.ollama_base_url,
        timeout_s=p.timeout_s,
        app_name=f"{conf.branding.name} {conf.branding.product}",  # ASCII-only: it becomes an HTTP header
    )


def list_models(container: Any, provider_id: str, key: str | None, base_url: str | None, prices: Prices | None = None) -> dict[str, Any]:
    """Models for this key, falling back to the curated list where the endpoint can't list models."""
    with secret_scope(key):
        try:
            models: list[ModelInfo] = provider_for(container, provider_id, key, base_url).list_models()
        except ProviderError as exc:
            curated = container.settings.config.providers.curated_models.get(provider_id, [])
            if exc.kind in (ErrorKind.NOT_FOUND, ErrorKind.BAD_REQUEST) and curated:
                return {"models": [{"id": m, "label": m} for m in curated], "source": "curated", "warning": exc.user_message}
            raise
    if prices is not None:
        for m in models:
            if m.input_price is not None or m.output_price is not None:
                prices[m.id] = (m.input_price, m.output_price)
    return {"models": [m.to_dict() for m in models], "source": "provider"}


def test_key(container: Any, provider_id: str, key: str | None, base_url: str | None, model: str | None = None) -> dict[str, Any]:
    """Validate a key with the cheapest call available. Never raises; returns a user-safe result."""
    t0 = time.perf_counter()
    with secret_scope(key):
        try:
            prov = provider_for(container, provider_id, key, base_url)
            try:
                info = prov.test_key()
            except ProviderError as exc:
                # endpoints without a model list: fall back to a one-token chat call when a model is known
                if exc.kind not in (ErrorKind.NOT_FOUND, ErrorKind.BAD_REQUEST) or not model:
                    raise
                prov.chat([ChatMessage("user", "ping")], model, 1)
                info = {"ok": True, "models": None}
        except ProviderError as exc:
            return {"ok": False, "error": exc.to_dict(), "latency_ms": round((time.perf_counter() - t0) * 1000)}
    return {**info, "latency_ms": round((time.perf_counter() - t0) * 1000)}


def run_turn(
    container: Any, req: ChatRequest, user_id: str, key: str | None, max_tokens: int, prices: Prices | None = None
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Synchronous (event, data) stream for one chat turn: for UIs without an event loop (Streamlit)."""
    loop = asyncio.new_event_loop()
    with secret_scope(key):
        try:
            try:
                prov = provider_for(container, req.provider, key, req.base_url)
            except ProviderError as exc:
                yield "error", exc.to_dict()
                yield "done", {"status": "error"}
                return
            agen = ChatOrchestrator(container).events(req, user_id, prov, req.provider, max_tokens, None, prices).__aiter__()
            while True:
                try:
                    item = loop.run_until_complete(agen.__anext__())
                except StopAsyncIteration:
                    break
                yield item
        finally:
            loop.close()
