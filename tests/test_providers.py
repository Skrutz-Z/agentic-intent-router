"""Provider adapters against mocked HTTP (httpx.MockTransport). No network, no real keys."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.providers import ErrorKind, ProviderError, build_provider, check_custom_url
from app.providers.anthropic import AnthropicProvider
from app.providers.base import ChatMessage, Usage, merge_roles, split_system
from app.providers.gemini import GeminiProvider
from app.providers.mock import MockProvider
from app.providers.openai_compat import OpenAICompatProvider

# Assembled at runtime so no key-shaped literal lives in the repo.
FAKE_KEY = "-".join(["fake", "provider", "key", "for", "tests", "0123456789"])
MSGS = [ChatMessage("system", "Be brief."), ChatMessage("user", "Hi"), ChatMessage("user", "there")]

Handler = Callable[[httpx.Request], httpx.Response]


def sse_body(*events: tuple[str | None, Any]) -> bytes:
    out = []
    for name, data in events:
        if name:
            out.append(f"event: {name}")
        out.append("data: " + (data if isinstance(data, str) else json.dumps(data)))
        out.append("")
    return ("\n".join(out) + "\n").encode()


def make(cls: type, handler: Handler, base: str, **kw: Any) -> Any:
    return cls(FAKE_KEY, base, transport=httpx.MockTransport(handler), async_transport=httpx.MockTransport(handler), **kw)


def collect(provider: Any, **kw: Any) -> tuple[str, Usage]:
    async def go() -> tuple[str, Usage]:
        text, usage = "", Usage()
        async for ch in provider.stream(MSGS, "m", 64, **kw):
            text += ch.text
            if ch.usage:
                usage = Usage(max(usage.input_tokens, ch.usage.input_tokens), max(usage.output_tokens, ch.usage.output_tokens))
        return text, usage

    return asyncio.run(go())


# ---------------------------------------------------------------- helpers
def test_split_and_merge_roles() -> None:
    system, rest = split_system(MSGS)
    assert system == "Be brief."
    merged = merge_roles(rest)
    assert len(merged) == 1 and merged[0].content == "Hi\n\nthere"


# ---------------------------------------------------------------- OpenAI-compatible
def test_openai_list_models_filters_non_chat_and_sends_bearer() -> None:
    seen: dict[str, Any] = {}

    def h(req: httpx.Request) -> httpx.Response:
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(200, json={"data": [{"id": "gpt-x"}, {"id": "text-embedding-3-small"}, {"id": "whisper-1"}, {"id": "tts-1"}]})

    models = make(OpenAICompatProvider, h, "https://api.example.test/v1").list_models()
    assert [m.id for m in models] == ["gpt-x"]
    assert seen["auth"] == f"Bearer {FAKE_KEY}"


def test_openrouter_pricing_is_per_million_and_title_header() -> None:
    seen: dict[str, Any] = {}

    def h(req: httpx.Request) -> httpx.Response:
        seen.update(req.headers)
        return httpx.Response(
            200,
            json={
                "data": [{"id": "vendor/model", "name": "Model", "context_length": 8000, "pricing": {"prompt": "0.000001", "completion": "0.000002"}}]
            },
        )

    p = make(OpenAICompatProvider, h, "https://or.example.test/api/v1", provider_id="openrouter", app_name="Momentuum blue")
    m = p.list_models()[0]
    assert (m.input_price, m.output_price) == (1.0, 2.0)
    assert m.context_length == 8000 and seen["x-title"] == "Momentuum blue"


def test_openai_chat_body_and_usage() -> None:
    seen: dict[str, Any] = {}

    def h(req: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hello"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}})

    r = make(OpenAICompatProvider, h, "https://api.example.test/v1").chat(MSGS, "gpt-x", 50, json_mode=True)
    assert r.text == "hello" and r.usage == Usage(5, 2)
    assert seen["body"]["max_completion_tokens"] == 50 and seen["body"]["response_format"] == {"type": "json_object"}
    assert seen["body"]["messages"][0] == {"role": "system", "content": "Be brief."}


def test_groq_uses_max_tokens_and_json_mode_retry() -> None:
    bodies: list[dict[str, Any]] = []

    def h(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        bodies.append(body)
        if "response_format" in body:
            return httpx.Response(400, json={"error": {"message": "response_format is not supported"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    r = make(OpenAICompatProvider, h, "https://groq.example.test/v1", provider_id="groq").chat(MSGS, "llama", 40, json_mode=True)
    assert r.text == "{}" and len(bodies) == 2 and bodies[0]["max_tokens"] == 40 and "response_format" not in bodies[1]


def test_openai_stream_text_and_usage() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        body = sse_body(
            (None, {"choices": [{"delta": {"content": "Hel"}}]}),
            (None, {"choices": [{"delta": {"content": "lo"}}]}),
            (None, {"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 2}}),
            (None, "[DONE]"),
        )
        return httpx.Response(200, content=b": keep-alive\n\n" + body, headers={"content-type": "text/event-stream"})

    assert collect(make(OpenAICompatProvider, h, "https://api.example.test/v1")) == ("Hello", Usage(9, 2))


def test_openai_stream_retries_without_stream_options() -> None:
    calls: list[dict[str, Any]] = []

    def h(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        calls.append(body)
        if "stream_options" in body:
            return httpx.Response(400, json={"error": {"message": "Unknown field stream_options"}})
        return httpx.Response(200, content=sse_body((None, {"choices": [{"delta": {"content": "ok"}}]}), (None, "[DONE]")))

    text, _ = collect(make(OpenAICompatProvider, h, "https://custom.example.test/v1", provider_id="custom"))
    assert text == "ok" and len(calls) == 2


def test_openai_stream_error_chunk_raises() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse_body((None, {"error": {"message": "overloaded"}})))

    with pytest.raises(ProviderError):
        collect(make(OpenAICompatProvider, h, "https://api.example.test/v1"))


# ---------------------------------------------------------------- Anthropic
def test_anthropic_headers_body_and_chat() -> None:
    seen: dict[str, Any] = {}

    def h(req: httpx.Request) -> httpx.Response:
        seen["headers"], seen["body"] = req.headers, json.loads(req.content)
        return httpx.Response(200, json={"content": [{"type": "text", "text": "hi"}], "usage": {"input_tokens": 3, "output_tokens": 1}})

    r = make(AnthropicProvider, h, "https://anthropic.example.test/v1").chat(MSGS, "m", 20, temperature=0.0)
    assert r.text == "hi" and r.usage == Usage(3, 1)
    assert seen["headers"]["x-api-key"] == FAKE_KEY and seen["headers"]["anthropic-version"] == "2023-06-01"
    assert "authorization" not in seen["headers"]
    assert seen["body"]["system"] == "Be brief." and seen["body"]["messages"] == [{"role": "user", "content": "Hi\n\nthere"}]


def test_anthropic_list_models_paginates() -> None:
    pages = [
        {"data": [{"id": "a", "display_name": "A"}], "has_more": True, "last_id": "a"},
        {"data": [{"id": "b"}], "has_more": False},
    ]

    def h(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=pages[1] if req.url.params.get("after_id") == "a" else pages[0])

    models = make(AnthropicProvider, h, "https://anthropic.example.test/v1").list_models()
    assert [(m.id, m.label) for m in models] == [("a", "A"), ("b", "b")]


def test_anthropic_stream() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=sse_body(
                ("message_start", {"type": "message_start", "message": {"usage": {"input_tokens": 7, "output_tokens": 1}}}),
                ("content_block_delta", {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Yo"}}),
                ("ping", {"type": "ping"}),
                ("content_block_delta", {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "!"}}),
                ("message_delta", {"type": "message_delta", "usage": {"output_tokens": 4}}),
                ("message_stop", {"type": "message_stop"}),
            ),
        )

    assert collect(make(AnthropicProvider, h, "https://anthropic.example.test/v1")) == ("Yo!", Usage(7, 4))


@pytest.mark.parametrize(
    ("etype", "kind"),
    [("overloaded_error", ErrorKind.UPSTREAM), ("rate_limit_error", ErrorKind.RATE_LIMIT), ("invalid_request_error", ErrorKind.BAD_REQUEST)],
)
def test_anthropic_stream_error_event(etype: str, kind: ErrorKind) -> None:
    def h(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse_body(("error", {"type": "error", "error": {"type": etype, "message": "x"}})))

    with pytest.raises(ProviderError) as ei:
        collect(make(AnthropicProvider, h, "https://anthropic.example.test/v1"))
    assert ei.value.kind == kind


# ---------------------------------------------------------------- Gemini
def test_gemini_key_in_header_never_in_url() -> None:
    seen: dict[str, Any] = {}

    def h(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["headers"], seen["body"] = str(req.url), req.headers, json.loads(req.content)
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}, {"text": "ok"}]}}],
                "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 1, "thoughtsTokenCount": 2},
            },
        )

    r = make(GeminiProvider, h, "https://gemini.example.test/v1beta").chat([*MSGS, ChatMessage("assistant", "A")], "gemini-x", 30, json_mode=True)
    assert r.text == "ok" and r.usage == Usage(4, 3)
    assert FAKE_KEY not in seen["url"] and seen["headers"]["x-goog-api-key"] == FAKE_KEY
    assert seen["url"].endswith("/models/gemini-x:generateContent")
    assert seen["body"]["systemInstruction"] == {"parts": [{"text": "Be brief."}]}
    assert [c["role"] for c in seen["body"]["contents"]] == ["user", "model"]
    assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"


def test_gemini_list_models_filters_generate_content() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "models": [
                    {"name": "models/gemini-b", "displayName": "B", "supportedGenerationMethods": ["generateContent"], "inputTokenLimit": 1000},
                    {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
                    {"name": "models/gemini-a", "supportedGenerationMethods": ["generateContent", "countTokens"]},
                ]
            },
        )

    models = make(GeminiProvider, h, "https://gemini.example.test/v1beta").list_models()
    assert [m.id for m in models] == ["gemini-a", "gemini-b"] and models[1].context_length == 1000


def test_gemini_stream_and_block() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        assert req.url.params["alt"] == "sse"
        return httpx.Response(
            200,
            content=sse_body(
                (None, {"candidates": [{"content": {"parts": [{"text": "A"}]}}]}),
                (
                    None,
                    {"candidates": [{"content": {"parts": [{"text": "B"}]}}], "usageMetadata": {"promptTokenCount": 2, "candidatesTokenCount": 2}},
                ),
            ),
        )

    assert collect(make(GeminiProvider, h, "https://gemini.example.test/v1beta")) == ("AB", Usage(2, 2))

    def blocked(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})

    with pytest.raises(ProviderError):
        make(GeminiProvider, blocked, "https://gemini.example.test/v1beta").chat(MSGS, "g", 10)


# ---------------------------------------------------------------- error classification
@pytest.mark.parametrize(
    ("status", "body", "kind"),
    [
        (401, {"error": {"message": "Incorrect API key provided"}}, ErrorKind.AUTH),
        (400, {"error": {"message": "API key not valid. Please pass a valid API key."}}, ErrorKind.AUTH),
        (402, {"error": {"message": "Insufficient credits"}}, ErrorKind.QUOTA),
        (429, {"error": {"message": "You exceeded your current quota"}}, ErrorKind.QUOTA),
        (429, {"error": {"message": "Rate limit reached"}}, ErrorKind.RATE_LIMIT),
        (403, {"error": {"message": "model access denied"}}, ErrorKind.PERMISSION),
        (404, {"error": {"message": "no such model"}}, ErrorKind.NOT_FOUND),
        (529, {"error": {"type": "overloaded_error"}}, ErrorKind.UPSTREAM),
        (504, "gateway timeout", ErrorKind.TIMEOUT),
        (422, {"error": {"message": "bad"}}, ErrorKind.BAD_REQUEST),
    ],
)
def test_error_classification(status: int, body: Any, kind: ErrorKind) -> None:
    def h(req: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body) if isinstance(body, dict) else httpx.Response(status, text=body)

    with pytest.raises(ProviderError) as ei:
        make(OpenAICompatProvider, h, "https://api.example.test/v1").chat(MSGS, "m", 5)
    assert ei.value.kind == kind and ei.value.user_message


def test_retry_after_and_stream_error_status() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "slow down"}}, headers={"retry-after": "3"})

    p = make(AnthropicProvider, h, "https://anthropic.example.test/v1")
    with pytest.raises(ProviderError) as ei:
        collect(p)
    assert ei.value.kind == ErrorKind.RATE_LIMIT and ei.value.retry_after == 3.0
    assert ei.value.to_dict()["kind"] == "rate_limit"


def test_transport_errors_are_classified() -> None:
    def timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    def down(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    with pytest.raises(ProviderError) as ei:
        make(GeminiProvider, timeout, "https://g.example.test/v1beta").chat(MSGS, "g", 5)
    assert ei.value.kind == ErrorKind.TIMEOUT
    with pytest.raises(ProviderError) as ei:
        make(AnthropicProvider, down, "https://a.example.test/v1").list_models()
    assert ei.value.kind == ErrorKind.NETWORK


def test_redirects_are_not_followed() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})

    with pytest.raises(ProviderError):
        make(OpenAICompatProvider, h, "https://api.example.test/v1").chat(MSGS, "m", 5)


# ---------------------------------------------------------------- factory and URL policy
def _build(pid: str, key: str | None = FAKE_KEY, **kw: Any) -> Any:
    args: dict[str, Any] = {
        "enabled": ["openai", "anthropic", "gemini", "groq", "custom", "ollama", "mock"],
        "mock_enabled": True,
        "allow_private": False,
        "ollama_base_url": "http://127.0.0.1:11434",
        "timeout_s": 5,
    }
    args.update(kw)
    return build_provider(pid, key, **args)


def test_factory_builds_each_adapter() -> None:
    assert isinstance(_build("openai"), OpenAICompatProvider)
    assert isinstance(_build("anthropic"), AnthropicProvider)
    assert isinstance(_build("gemini"), GeminiProvider)
    assert _build("groq").base_url == "https://api.groq.com/openai/v1"
    assert _build("ollama", None).base_url == "http://127.0.0.1:11434/v1"
    assert isinstance(_build("mock", None), MockProvider)


@pytest.mark.parametrize(
    ("pid", "key", "kw", "kind"),
    [
        ("mistral", FAKE_KEY, {}, ErrorKind.CONFIG),  # not enabled
        ("mock", None, {"mock_enabled": False}, ErrorKind.CONFIG),
        ("openai", None, {}, ErrorKind.AUTH),
        ("custom", None, {}, ErrorKind.BLOCKED_URL),
    ],
)
def test_factory_rejections(pid: str, key: str | None, kw: dict[str, Any], kind: ErrorKind) -> None:
    with pytest.raises(ProviderError) as ei:
        _build(pid, key, **kw)
    assert ei.value.kind == kind


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/v1",
        "https://user:pw@example.com/v1",
        "http://169.254.169.254/latest",
        "http://metadata.google.internal/",
        "http://127.0.0.1:8080/v1",
        "https://localhost/v1",
        "http://10.0.0.5/v1",
        "https://[::1]/v1",
    ],
)
def test_custom_url_policy_blocks(url: str) -> None:
    with pytest.raises(ProviderError) as ei:
        check_custom_url(url, allow_private=False)
    assert ei.value.kind == ErrorKind.BLOCKED_URL


def test_custom_url_policy_allows(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    def fake_getaddrinfo(host: str, *a: Any, **k: Any) -> list[Any]:
        ip = "93.184.215.14" if host == "llm.example.com" else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    assert check_custom_url("https://llm.example.com/v1/", allow_private=False) == "https://llm.example.com/v1"
    with pytest.raises(ProviderError):
        check_custom_url("http://llm.example.com/v1", allow_private=False)  # plain http to a public host
    assert check_custom_url("http://127.0.0.1:1234/v1", allow_private=True) == "http://127.0.0.1:1234/v1"
    with pytest.raises(ProviderError):
        check_custom_url("http://169.254.169.254/", allow_private=True)  # metadata is never allowed


def test_custom_url_unresolvable(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    def boom(*a: Any, **k: Any) -> Any:
        raise socket.gaierror("nope")

    monkeypatch.setattr(socket, "getaddrinfo", boom)
    with pytest.raises(ProviderError) as ei:
        check_custom_url("https://nowhere.invalid/v1", allow_private=False)
    assert ei.value.kind == ErrorKind.NETWORK


# ---------------------------------------------------------------- mock provider
def test_mock_provider_markdown_and_failure() -> None:
    p = MockProvider(None, "mock://")
    p.delay_s = 0
    assert [m.id for m in p.list_models()] == ["demo-large", "demo-fast"]
    assert "```python" in p.chat([ChatMessage("user", "write python code")], "demo-large", 100).text
    assert "| Plan |" in p.chat([ChatMessage("user", "compare plans in a table")], "demo-large", 100).text
    text, usage = collect(p)
    assert text and usage.output_tokens > 0
    with pytest.raises(ProviderError):
        p.chat([ChatMessage("user", "x")], "demo-large", 10, json_mode=True)
    with pytest.raises(ProviderError):
        p.chat([ChatMessage("user", "please fail the mock")], "demo-large", 10)
