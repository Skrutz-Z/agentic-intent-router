"""The provider interface every BYOK adapter implements, plus shared HTTP/SSE helpers."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

import httpx

from app.providers.secrets import scrub

Role = Literal["system", "user", "assistant"]


class ErrorKind(StrEnum):
    AUTH = "auth"  # invalid / revoked key
    PERMISSION = "permission"  # key valid but not allowed (model access, region, org)
    QUOTA = "quota"  # out of credit / billing / hard quota
    RATE_LIMIT = "rate_limit"  # too many requests right now
    NOT_FOUND = "not_found"  # unknown model or endpoint
    BAD_REQUEST = "bad_request"
    TIMEOUT = "timeout"
    NETWORK = "network"
    UPSTREAM = "upstream"  # provider 5xx / overloaded
    BLOCKED_URL = "blocked_url"  # custom endpoint rejected by our SSRF policy
    CONFIG = "config"


USER_MESSAGES = {
    ErrorKind.AUTH: "The API key was rejected. Check that it is correct and still active.",
    ErrorKind.PERMISSION: "The key is valid but not allowed to use this model or endpoint.",
    ErrorKind.QUOTA: "The key has run out of quota or credit. Check billing with the provider.",
    ErrorKind.RATE_LIMIT: "The provider is rate-limiting this key. Wait a moment and try again.",
    ErrorKind.NOT_FOUND: "The provider doesn't recognise this model. Pick another one from the list.",
    ErrorKind.BAD_REQUEST: "The provider rejected the request.",
    ErrorKind.TIMEOUT: "The provider took too long to respond.",
    ErrorKind.NETWORK: "Couldn't reach the provider. Check the network or the base URL.",
    ErrorKind.UPSTREAM: "The provider had an internal error or is overloaded. Try again shortly.",
    ErrorKind.BLOCKED_URL: "This endpoint URL is not allowed by the server's network policy.",
    ErrorKind.CONFIG: "This provider is not configured on the server.",
}


class ProviderError(Exception):
    """A provider failure with a user-safe message. Never contains the API key."""

    def __init__(self, kind: ErrorKind, detail: str = "", status: int | None = None, retry_after: float | None = None) -> None:
        self.kind = kind
        self.status = status
        self.retry_after = retry_after
        self.detail = scrub(detail)[:300]
        super().__init__(f"{kind.value}: {self.detail}" if self.detail else kind.value)

    @property
    def user_message(self) -> str:
        base = USER_MESSAGES[self.kind]
        return f"{base} ({self.detail})" if self.detail and self.kind in (ErrorKind.BAD_REQUEST, ErrorKind.NOT_FOUND, ErrorKind.PERMISSION) else base

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind.value, "message": self.user_message, "status": self.status, "retry_after": self.retry_after}


@dataclass
class ChatMessage:
    role: Role
    content: str


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens)


@dataclass
class ChatResult:
    text: str
    usage: Usage = field(default_factory=Usage)


@dataclass
class ModelInfo:
    id: str
    label: str = ""
    context_length: int | None = None
    input_price: float | None = None  # USD per 1M input tokens, when the provider publishes it
    output_price: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label or self.id,
            "context_length": self.context_length,
            "input_price": self.input_price,
            "output_price": self.output_price,
        }


@dataclass
class StreamChunk:
    text: str = ""
    usage: Usage | None = None


class LLMProvider(ABC):
    """One adapter per provider family. Instances are per request and hold the key in memory only."""

    id: str = "base"

    def __init__(
        self,
        api_key: str | None,
        base_url: str,
        timeout_s: float = 60.0,
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key or None
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self._transport = transport
        self._async_transport = async_transport

    # ---- shared HTTP plumbing -------------------------------------------------------------
    def _timeout(self) -> httpx.Timeout:
        return httpx.Timeout(self.timeout_s, connect=min(10.0, self.timeout_s))

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self._timeout(), transport=self._transport, follow_redirects=False)

    def _aclient(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout(), transport=self._async_transport, follow_redirects=False)

    @abstractmethod
    def headers(self) -> dict[str, str]: ...

    # ---- interface ------------------------------------------------------------------------
    @abstractmethod
    def list_models(self) -> list[ModelInfo]: ...

    @abstractmethod
    def chat(
        self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float | None = None, json_mode: bool = False
    ) -> ChatResult: ...

    @abstractmethod
    def stream(self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float | None = None) -> AsyncIterator[StreamChunk]: ...

    def test_key(self) -> dict[str, Any]:
        """Validate the key with the cheapest call available (listing models costs no tokens)."""
        models = self.list_models()
        return {"ok": True, "models": len(models)}


# ---- helpers shared by the adapters ---------------------------------------------------------
def split_system(messages: Iterable[ChatMessage]) -> tuple[str, list[ChatMessage]]:
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    rest = [m for m in messages if m.role != "system"]
    return system, rest


def merge_roles(messages: list[ChatMessage]) -> list[ChatMessage]:
    """Providers that require strict user/assistant alternation get consecutive same-role turns merged."""
    out: list[ChatMessage] = []
    for m in messages:
        if out and out[-1].role == m.role:
            out[-1] = ChatMessage(m.role, out[-1].content + "\n\n" + m.content)
        else:
            out.append(ChatMessage(m.role, m.content))
    if out and out[0].role == "assistant":
        out.insert(0, ChatMessage("user", "(conversation continues)"))
    return out


_QUOTA_HINT = re.compile(r"quota|insufficient|billing|credit|exceeded your current|payment|RESOURCE_EXHAUSTED.*(?:quota|billing)", re.I)
_AUTH_HINT = re.compile(
    r"API_KEY_INVALID|api key not valid|invalid[ _-]?api[ _-]?key|incorrect api key|invalid x-api-key|unauthori[sz]ed|authentication", re.I
)


def error_text(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except (json.JSONDecodeError, ValueError):
        return resp.text[:300]
    err = body.get("error", body) if isinstance(body, dict) else body
    if isinstance(err, dict):
        return str(err.get("message") or err.get("type") or err.get("status") or err)
    return str(err)


def raise_for_status(resp: httpx.Response) -> None:
    if 300 <= resp.status_code < 400:  # redirects are never followed (SSRF); a provider API shouldn't send them
        raise ProviderError(ErrorKind.UPSTREAM, f"unexpected redirect (HTTP {resp.status_code}); check the base URL", status=resp.status_code)
    if resp.status_code < 400:
        return
    text = error_text(resp)
    status = resp.status_code
    retry = resp.headers.get("retry-after")
    retry_after = float(retry) if retry and retry.replace(".", "", 1).isdigit() else None
    if status == 401 or (status in (400, 403) and _AUTH_HINT.search(text)):
        kind = ErrorKind.AUTH
    elif status == 402 or (status in (403, 429) and _QUOTA_HINT.search(text)):
        kind = ErrorKind.QUOTA
    elif status == 403:
        kind = ErrorKind.PERMISSION
    elif status == 429:
        kind = ErrorKind.RATE_LIMIT
    elif status == 404:
        kind = ErrorKind.NOT_FOUND
    elif status in (408, 504):
        kind = ErrorKind.TIMEOUT
    elif status >= 500 or status == 529:
        kind = ErrorKind.UPSTREAM
    else:
        kind = ErrorKind.BAD_REQUEST
    raise ProviderError(kind, text, status=status, retry_after=retry_after)


def parse_json(resp: httpx.Response) -> Any:
    """Decode a successful response body, turning non-JSON (e.g. an HTML error page) into a ProviderError."""
    try:
        return resp.json()
    except ValueError:
        raise ProviderError(ErrorKind.UPSTREAM, "the provider returned a response that is not JSON; check the base URL") from None


def transport_error(exc: Exception) -> ProviderError:
    if isinstance(exc, httpx.TimeoutException):
        return ProviderError(ErrorKind.TIMEOUT)
    return ProviderError(ErrorKind.NETWORK, type(exc).__name__)


async def aread_error(resp: httpx.Response) -> None:
    """For streaming responses: read the body before classifying the error."""
    if resp.status_code >= 400:
        await resp.aread()
        raise_for_status(resp)


async def sse_events(resp: httpx.Response) -> AsyncIterator[tuple[str, str]]:
    """Yield (event, data) pairs from a text/event-stream response."""
    event, data_lines = "message", []
    async for line in resp.aiter_lines():
        if line == "":
            if data_lines:
                yield event, "\n".join(data_lines)
            event, data_lines = "message", []
            continue
        if line.startswith(":"):
            continue  # comment / keep-alive (OpenRouter sends ": OPENROUTER PROCESSING")
        name, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if name == "event":
            event = value
        elif name == "data":
            data_lines.append(value)
    if data_lines:
        yield event, "\n".join(data_lines)
