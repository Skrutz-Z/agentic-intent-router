"""Bring-your-own-key LLM providers behind one interface (chat, stream, list_models)."""

from app.providers.base import ChatMessage, ChatResult, ErrorKind, LLMProvider, ModelInfo, ProviderError, StreamChunk, Usage
from app.providers.catalog import SPECS, build_provider, check_custom_url, enabled_specs

__all__ = [
    "SPECS",
    "ChatMessage",
    "ChatResult",
    "ErrorKind",
    "LLMProvider",
    "ModelInfo",
    "ProviderError",
    "StreamChunk",
    "Usage",
    "build_provider",
    "check_custom_url",
    "enabled_specs",
]
