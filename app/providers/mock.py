"""Deterministic offline provider for demos, end-to-end tests and screenshots.

Enabled only when ENABLE_MOCK_PROVIDER=1. It never calls the network. Its answers are canned markdown
that exercise the UI (code blocks, tables, math), and it acknowledges the intent and assumptions it
was given in the system prompt, so the routing layer is visible end to end.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator

from app.providers.base import ChatMessage, ChatResult, ErrorKind, LLMProvider, ModelInfo, ProviderError, StreamChunk, Usage

MODELS = [ModelInfo("demo-large", "Demo Large", 128_000, 1.0, 3.0), ModelInfo("demo-fast", "Demo Fast", 32_000, 0.1, 0.4)]

CODE = '''Here's a compact, typed implementation:

```python
from collections import Counter


def top_words(text: str, n: int = 3) -> list[tuple[str, int]]:
    """Return the n most common words, case-insensitive."""
    words = [w.strip(".,!?").lower() for w in text.split()]
    return Counter(w for w in words if w).most_common(n)


print(top_words("the cat and the hat and the bat"))
# [('the', 3), ('and', 2), ('cat', 1)]
```

`Counter.most_common` is O(n log k), so it stays fast even on long documents.'''

TABLE = """| Plan | Seats | Monthly price | Support |
|---|---:|---:|---|
| Starter | 5 | $49 | Email |
| Team | 25 | $199 | Chat, next business day |
| Enterprise | Unlimited | Custom | 24/7 with named contact |

**Recommendation:** *Team* covers your 18 people with room to grow."""

MATH = r"""The compound growth after $n$ periods is

$$
A = P\left(1 + \frac{r}{k}\right)^{k n}
$$

With $P = 10{,}000$, $r = 5\%$ and monthly compounding ($k = 12$), after 3 years $A \approx 11{,}614.72$."""


def _intent_from_system(system: str) -> str:
    m = re.search(r"INTENT:\s*([a-z_+ ]+)", system)
    return m.group(1).strip() if m else "general_chat"


def _answer(system: str, user: str) -> str:
    low = user.lower()
    if "fail" in low and "mock" in low:
        raise ProviderError(ErrorKind.UPSTREAM, "simulated provider failure")
    if any(k in low for k in ("code", "python", "function", "script")):
        return CODE
    if any(k in low for k in ("table", "compare", "pricing", "plans")):
        return TABLE
    if any(k in low for k in ("math", "formula", "compound", "equation")):
        return MATH
    intent = _intent_from_system(system)
    facts = re.search(r"FACTS:\n(.*?)(?:\n\n[A-Z]+:|\Z)", system, re.S)
    lines = [f"Understood. Handling this as **{intent.replace('_', ' ')}**."]
    if facts and facts.group(1).strip():
        lines += ["", facts.group(1).strip()]
    lines += ["", "_This is the offline demo provider. Add your own API key in Settings for real answers._"]
    return "\n".join(lines)


class MockProvider(LLMProvider):
    id = "mock"
    delay_s = 0.012

    def headers(self) -> dict[str, str]:
        return {}

    def list_models(self) -> list[ModelInfo]:
        return list(MODELS)

    def chat(self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float | None = None, json_mode: bool = False) -> ChatResult:
        if json_mode:
            raise ProviderError(ErrorKind.BAD_REQUEST, "the demo provider has no router model; embedding routing is used")
        system = "\n".join(m.content for m in messages if m.role == "system")
        user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        text = _answer(system, user)
        return ChatResult(text, Usage(len(system + user) // 4, len(text) // 4))

    async def stream(self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float | None = None) -> AsyncIterator[StreamChunk]:
        system = "\n".join(m.content for m in messages if m.role == "system")
        user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        text = _answer(system, user)
        budget = max_tokens * 4
        for tok in re.findall(r"\s*\S+", text[:budget]):
            yield StreamChunk(text=tok)
            await asyncio.sleep(self.delay_s)
        yield StreamChunk(usage=Usage(len(system + user) // 4, min(len(text), budget) // 4))
