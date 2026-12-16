"""Which providers exist, how to build an adapter for one, and the network policy for custom URLs."""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from app.providers.anthropic import AnthropicProvider
from app.providers.base import ErrorKind, LLMProvider, ProviderError
from app.providers.gemini import GeminiProvider
from app.providers.mock import MockProvider
from app.providers.openai_compat import OpenAICompatProvider


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    base_url: str = ""
    needs_key: bool = True
    user_base_url: bool = False  # the user supplies the base URL (custom endpoint)
    key_url: str = ""  # where users create a key (shown as a hint in settings)
    key_hint: str = ""
    notes: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "needs_key": self.needs_key,
            "user_base_url": self.user_base_url,
            "default_base_url": self.base_url if self.user_base_url else "",
            "key_url": self.key_url,
            "key_hint": self.key_hint,
            "notes": self.notes,
        }


SPECS: dict[str, ProviderSpec] = {
    s.id: s
    for s in (
        ProviderSpec("openai", "OpenAI", "https://api.openai.com/v1", key_url="https://platform.openai.com/api-keys", key_hint="sk-…"),
        ProviderSpec(
            "anthropic", "Anthropic", "https://api.anthropic.com/v1", key_url="https://console.anthropic.com/settings/keys", key_hint="sk-ant-…"
        ),
        ProviderSpec(
            "gemini",
            "Google Gemini",
            "https://generativelanguage.googleapis.com/v1beta",
            key_url="https://aistudio.google.com/apikey",
            key_hint="AIza…",
        ),
        ProviderSpec("mistral", "Mistral", "https://api.mistral.ai/v1", key_url="https://console.mistral.ai/api-keys"),
        ProviderSpec("groq", "Groq", "https://api.groq.com/openai/v1", key_url="https://console.groq.com/keys", key_hint="gsk_…"),
        ProviderSpec(
            "openrouter",
            "OpenRouter",
            "https://openrouter.ai/api/v1",
            key_url="https://openrouter.ai/keys",
            key_hint="sk-or-…",
            notes="Shows live per-model pricing.",
        ),
        ProviderSpec(
            "custom",
            "OpenAI-compatible (custom URL)",
            "https://",
            needs_key=False,
            user_base_url=True,
            notes="Any server that speaks the OpenAI Chat Completions API. Key optional.",
        ),
        ProviderSpec("ollama", "Ollama (local, optional)", needs_key=False, notes="Runs on the server's machine; no key needed."),
        ProviderSpec("mock", "Demo (offline mock)", needs_key=False, notes="Canned answers for demos and tests. Enabled by ENABLE_MOCK_PROVIDER."),
    )
}


def enabled_specs(enabled: list[str], mock_enabled: bool) -> list[ProviderSpec]:
    return [SPECS[p] for p in enabled if p in SPECS and (p != "mock" or mock_enabled)]


# ---------------------------------------------------------------- SSRF policy for user URLs
_METADATA_HOSTS = {"metadata.google.internal", "metadata", "169.254.169.254", "fd00:ec2::254"}


def check_custom_url(url: str, allow_private: bool) -> str:
    """Validate a user-supplied base URL. Returns the normalised URL or raises ProviderError(BLOCKED_URL).

    Blocks non-http(s) schemes, credentials in the URL, cloud metadata endpoints, and (unless the
    operator allows it) loopback/private/link-local/reserved addresses, including hostnames that
    resolve to them. Redirects are never followed by the adapters, so a public URL can't bounce
    the request inward.
    """
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ProviderError(ErrorKind.BLOCKED_URL, "the base URL must start with https:// (or http:// for a private network)")
    if parts.username or parts.password:
        raise ProviderError(ErrorKind.BLOCKED_URL, "credentials in the URL are not allowed; use the key field")
    host = parts.hostname.lower()
    if host in _METADATA_HOSTS:
        raise ProviderError(ErrorKind.BLOCKED_URL, "cloud metadata endpoints are never allowed")
    try:
        infos = socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise ProviderError(ErrorKind.NETWORK, f"could not resolve {host}") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if str(ip) in _METADATA_HOSTS or (ip.version == 4 and ip in ipaddress.ip_network("169.254.0.0/16")):
            raise ProviderError(ErrorKind.BLOCKED_URL, "link-local / metadata addresses are never allowed")
        internal = ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified
        if internal and not allow_private:
            raise ProviderError(
                ErrorKind.BLOCKED_URL, f"{host} is a private/internal address; the server operator can allow this with ALLOW_PRIVATE_ENDPOINTS=1"
            )
    if parts.scheme == "http" and not allow_private:
        raise ProviderError(ErrorKind.BLOCKED_URL, "plain http is only allowed for private endpoints the operator has enabled")
    return url.strip().rstrip("/")


# ---------------------------------------------------------------- factory
def build_provider(
    provider_id: str,
    api_key: str | None,
    *,
    base_url: str | None = None,
    enabled: list[str],
    mock_enabled: bool,
    allow_private: bool,
    ollama_base_url: str,
    timeout_s: float,
    app_name: str = "",
    transport: Any = None,
    async_transport: Any = None,
) -> LLMProvider:
    if provider_id not in {s.id for s in enabled_specs(enabled, mock_enabled)}:
        raise ProviderError(ErrorKind.CONFIG, f"provider '{provider_id}' is not enabled")
    spec = SPECS[provider_id]
    if spec.needs_key and not api_key:
        raise ProviderError(ErrorKind.AUTH, "no API key was provided")
    kw = {"timeout_s": timeout_s, "transport": transport, "async_transport": async_transport}
    if provider_id == "mock":
        return MockProvider(None, "mock://", **kw)
    if provider_id == "anthropic":
        return AnthropicProvider(api_key, spec.base_url, **kw)
    if provider_id == "gemini":
        return GeminiProvider(api_key, spec.base_url, **kw)
    if provider_id == "ollama":
        # server-configured (trusted) URL; Ollama exposes the OpenAI-compatible API under /v1
        return OpenAICompatProvider(None, ollama_base_url.rstrip("/") + "/v1", provider_id="ollama", **kw)
    if provider_id == "custom":
        if not base_url:
            raise ProviderError(ErrorKind.BLOCKED_URL, "a base URL is required for a custom endpoint")
        return OpenAICompatProvider(api_key, check_custom_url(base_url, allow_private), provider_id="custom", **kw)
    return OpenAICompatProvider(api_key, spec.base_url, provider_id=provider_id, app_name=app_name, **kw)
