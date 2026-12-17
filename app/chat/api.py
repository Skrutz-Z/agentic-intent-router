"""HTTP endpoints for the v2 chat: public config, model listing, key test and the streaming chat."""

import ipaddress
import time
from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any

import anyio
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.branding import logos
from app.chat.models import ChatRequest, ModelsRequest, TestKeyRequest
from app.chat.orchestrator import ChatOrchestrator, sse
from app.providers import ErrorKind, LLMProvider, ProviderError, build_provider, enabled_specs
from app.providers.base import ChatMessage
from app.providers.secrets import secret_scope
from app.security import Principal

KEY_HEADER = "X-Provider-Key"


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def register_chat_routes(app: FastAPI, get_c: Callable[[], Any], user: Callable[..., Principal]) -> None:
    model_prices: dict[str, tuple[float | None, float | None]] = {}  # public list prices learned from provider model lists

    def cfg() -> Any:
        return get_c().settings.config

    def require_secure(request: Request) -> None:
        """Provider keys travel only over HTTPS. Plain HTTP is accepted from loopback (local dev) only."""
        c = cfg().chat
        if not c.require_https_for_keys:
            return
        scheme = request.url.scheme
        if c.trust_proxy_headers:
            scheme = request.headers.get("x-forwarded-proto", scheme).split(",")[0].strip()
        if scheme == "https" or _is_loopback(request.client.host if request.client else None):
            return
        raise HTTPException(400, "Provider keys must be sent over HTTPS.")

    def provider_for(provider_id: str, key: str | None, base_url: str | None) -> LLMProvider:
        conf = cfg()
        p = conf.providers
        return build_provider(
            provider_id,
            key,
            base_url=base_url,
            enabled=p.enabled,
            mock_enabled=p.enable_mock_provider,
            allow_private=p.allow_private_endpoints,
            ollama_base_url=get_c().settings.ollama_base_url,
            timeout_s=p.timeout_s,
            app_name=f"{conf.branding.name} {conf.branding.product}",  # ASCII-only: it becomes an HTTP header
        )

    # ---------------------------------------------------------------- public config for the UI
    @app.get("/api/config", tags=["chat"])
    def public_config() -> dict[str, Any]:
        conf = cfg()
        return {
            "branding": conf.branding.public() | {"logo": {k: (f"/brand/{v}" if v else None) for k, v in logos().items()}},
            "providers": [s.public() for s in enabled_specs(conf.providers.enabled, conf.providers.enable_mock_provider)],
            "limits": {
                "max_tokens_default": conf.chat.max_tokens_default,
                "max_tokens_cap": conf.chat.max_tokens_cap,
                "max_input_chars": conf.limits.max_input_chars,
            },
            "pii": {"default_on": True, "entities": conf.pii.entities},
            "hitl": {"enabled": conf.hitl.enabled},
            "policy_placeholders": get_c().policies.placeholders,
        }

    # ---------------------------------------------------------------- models for a key
    @app.post("/api/providers/{provider_id}/models", tags=["chat"])
    async def list_models(
        provider_id: str,
        body: ModelsRequest,
        request: Request,
        _: Annotated[Principal, Depends(user)],
        x_provider_key: Annotated[str | None, Header(alias=KEY_HEADER)] = None,
    ) -> dict[str, Any]:
        if x_provider_key:
            require_secure(request)
        with secret_scope(x_provider_key):
            try:
                prov = provider_for(provider_id, x_provider_key, body.base_url)
                models = await anyio.to_thread.run_sync(prov.list_models)
                source = "provider"
            except ProviderError as exc:
                curated = cfg().providers.curated_models.get(provider_id, [])
                if exc.kind in (ErrorKind.NOT_FOUND, ErrorKind.BAD_REQUEST) and curated:
                    return {"models": [{"id": m, "label": m} for m in curated], "source": "curated", "warning": exc.user_message}
                raise HTTPException(_status(exc), exc.to_dict()) from None
        for m in models:
            if m.input_price is not None or m.output_price is not None:
                model_prices[m.id] = (m.input_price, m.output_price)
        return {"models": [m.to_dict() for m in models], "source": source}

    # ---------------------------------------------------------------- validate a key
    @app.post("/api/providers/{provider_id}/test", tags=["chat"])
    async def test_key(
        provider_id: str,
        body: TestKeyRequest,
        request: Request,
        _: Annotated[Principal, Depends(user)],
        x_provider_key: Annotated[str | None, Header(alias=KEY_HEADER)] = None,
    ) -> dict[str, Any]:
        if x_provider_key:
            require_secure(request)
        t0 = time.perf_counter()
        with secret_scope(x_provider_key):
            try:
                prov = provider_for(provider_id, x_provider_key, body.base_url)
                try:
                    info = await anyio.to_thread.run_sync(prov.test_key)
                except ProviderError as exc:
                    # endpoints without a model list: fall back to a one-token chat call when a model is known
                    if exc.kind not in (ErrorKind.NOT_FOUND, ErrorKind.BAD_REQUEST) or not body.model:
                        raise
                    await anyio.to_thread.run_sync(lambda: prov.chat([ChatMessage("user", "ping")], body.model or "", 1))
                    info = {"ok": True, "models": None}
            except ProviderError as exc:
                return {"ok": False, "error": exc.to_dict(), "latency_ms": round((time.perf_counter() - t0) * 1000)}
        return {**info, "latency_ms": round((time.perf_counter() - t0) * 1000)}

    # ---------------------------------------------------------------- streaming chat
    @app.post("/api/chat", tags=["chat"])
    async def chat(
        body: ChatRequest,
        request: Request,
        p: Annotated[Principal, Depends(user)],
        x_provider_key: Annotated[str | None, Header(alias=KEY_HEADER)] = None,
    ) -> StreamingResponse:
        if x_provider_key:
            require_secure(request)
        if body.messages[-1].role != "user":
            raise HTTPException(422, "The last message must be from the user.")
        conf = cfg()
        max_tokens = min(body.max_tokens or conf.chat.max_tokens_default, conf.chat.max_tokens_cap)
        key = x_provider_key
        with secret_scope(key):
            try:
                prov = provider_for(body.provider, key, body.base_url)
            except ProviderError as exc:
                raise HTTPException(_status(exc), exc.to_dict()) from None
        orch = ChatOrchestrator(get_c())

        async def events() -> AsyncIterator[str]:
            with secret_scope(key):
                try:
                    async for chunk in orch.run(body, p.name, prov, body.provider, max_tokens, request.is_disconnected, model_prices):
                        yield chunk
                except Exception:  # never leak internals (or a key) into the stream
                    import logging

                    logging.getLogger(__name__).exception("chat stream failed")
                    yield sse("error", {"kind": "server", "message": "Something went wrong on the server. The request was logged."})
                    yield sse("done", {"status": "error"})

        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-store", "X-Accel-Buffering": "no"})


def _status(exc: ProviderError) -> int:
    return {
        ErrorKind.AUTH: 401,
        ErrorKind.PERMISSION: 403,
        ErrorKind.QUOTA: 402,
        ErrorKind.RATE_LIMIT: 429,
        ErrorKind.NOT_FOUND: 404,
        ErrorKind.BLOCKED_URL: 400,
        ErrorKind.CONFIG: 400,
        ErrorKind.TIMEOUT: 504,
        ErrorKind.NETWORK: 502,
        ErrorKind.UPSTREAM: 502,
    }.get(exc.kind, 400)
