"""Tamper-evident audit log.

Every event is one JSON line holding the SHA-256 hash of the previous line, so
editing or deleting any past record breaks the chain and ``verify()`` reports
where. String values are PII-redacted before they are written.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .guardrails import redact

GENESIS = "0" * 64


def _scrub(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    return value


def _digest(record: dict) -> str:
    body = {k: v for k, v in record.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


class AuditLog:
    def __init__(self, path: str | Path | None = None):
        """``path=None`` keeps the log in memory (tests, demos)."""
        self.path = Path(path) if path else None
        self.records: list[dict] = []
        if self.path and self.path.exists():
            self.records = [json.loads(line) for line in self.path.read_text().splitlines() if line]

    @property
    def last_hash(self) -> str:
        return self.records[-1]["hash"] if self.records else GENESIS

    def append(self, event: str, **data) -> dict:
        record = {
            "seq": len(self.records),
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "event": event,
            "data": _scrub(data),
            "prev": self.last_hash,
        }
        record["hash"] = _digest(record)
        self.records.append(record)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, sort_keys=True) + "\n")
        return record

    def verify(self) -> tuple[bool, int | None]:
        """Return ``(True, None)`` if the chain is intact, else ``(False, first_bad_seq)``."""
        prev = GENESIS
        for i, r in enumerate(self.records):
            if r.get("prev") != prev or r.get("hash") != _digest(r) or r.get("seq") != i:
                return False, i
            prev = r["hash"]
        return True, None
