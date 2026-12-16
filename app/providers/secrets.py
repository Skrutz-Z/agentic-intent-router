"""Keep provider API keys out of logs, errors, traces and stored records.

Keys arrive per request in a header, are registered here for the lifetime of that request
(a context variable, so concurrent requests never see each other's keys), and every log
record and error message is scrubbed of:
  * the exact key values registered for the current request, and
  * anything that looks like a provider key (well-known prefixes) or a bearer token.
"""

from __future__ import annotations

import contextvars
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager

REDACTED = "[REDACTED_KEY]"

# Well-known key shapes. Deliberately broad: a false positive only hides a harmless string.
_KEY_PATTERNS = re.compile(
    r"(?:"
    r"sk-(?:ant-|or-|proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{12,}"  # OpenAI, Anthropic, OpenRouter, ...
    r"|AIza[0-9A-Za-z_\-]{20,}"  # Google
    r"|gsk_[A-Za-z0-9]{20,}"  # Groq
    r"|xai-[A-Za-z0-9]{20,}"
    r"|(?i:bearer)\s+[A-Za-z0-9._\-]{16,}"  # Authorization headers
    r"|(?i:x-(?:api|goog-api|provider)-key)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9._\-]{8,}"
    r")"
)

_active: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar("provider_secrets", default=())


def register(*secrets: str | None) -> None:
    """Mark values as secret for the current context (request)."""
    vals = tuple(s for s in secrets if s and len(s) >= 6)
    if vals:
        _active.set(_active.get() + vals)


@contextmanager
def secret_scope(*secrets: str | None) -> Iterator[None]:
    token = _active.set(_active.get() + tuple(s for s in secrets if s and len(s) >= 6))
    try:
        yield
    finally:
        _active.reset(token)


def scrub(text: object) -> str:
    s = str(text)
    for secret in sorted(_active.get(), key=len, reverse=True):
        if secret in s:
            s = s.replace(secret, REDACTED)
    return _KEY_PATTERNS.sub(REDACTED, s)


_installed = False


def install_log_scrubber() -> None:
    """Scrub every log record at creation time (message, args and traceback text). Idempotent."""
    global _installed
    if _installed:
        return
    base_factory = logging.getLogRecordFactory()

    def factory(*args: object, **kwargs: object) -> logging.LogRecord:
        record = base_factory(*args, **kwargs)
        try:
            record.msg = scrub(record.getMessage())
            record.args = ()
            if record.exc_info and record.exc_info[0] is not None:
                record.exc_text = scrub(logging.Formatter().formatException(record.exc_info))
        except Exception:  # pragma: no cover - logging must never fail
            record.msg, record.args = "[log message dropped: could not be scrubbed]", ()
        return record

    logging.setLogRecordFactory(factory)
    # httpx/httpcore log full request lines; keep them quiet regardless of the app log level.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    _installed = True
