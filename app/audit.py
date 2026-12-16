"""Append-only, hash-chained audit log.

hash_n = sha256(canonical_json(row_n fields) + prev_hash). Any edit, insertion or deletion
inside the chain breaks verification. Retention purges move an anchor forward.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.storage import Database

GENESIS = "0" * 64
FIELDS = (
    "ts",
    "request_id",
    "event",
    "redacted_input",
    "intents",
    "confidence",
    "route",
    "hitl_decision",
    "reviewer_id",
    "model",
    "model_version",
    "details",
)


def utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def compute_hash(row: dict[str, Any], prev_hash: str) -> str:
    payload = json.dumps({k: row.get(k) for k in FIELDS}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256((payload + prev_hash).encode("utf-8")).hexdigest()


@dataclass
class VerifyResult:
    ok: bool
    rows: int
    first_bad_id: int | None = None
    message: str = ""


class AuditLog:
    def __init__(self, db: Database) -> None:
        self.db = db

    def append(
        self,
        event: str,
        request_id: str | None = None,
        redacted_input: str | None = None,
        intents: list[str] | None = None,
        confidence: float | None = None,
        route: str | None = None,
        hitl_decision: str | None = None,
        reviewer_id: str | None = None,
        model: str | None = None,
        model_version: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> str:
        row: dict[str, Any] = {
            "ts": utcnow(),
            "request_id": request_id,
            "event": event,
            "redacted_input": redacted_input,
            "intents": json.dumps(intents) if intents is not None else None,
            "confidence": round(confidence, 4) if confidence is not None else None,
            "route": route,
            "hitl_decision": hitl_decision,
            "reviewer_id": reviewer_id,
            "model": model,
            "model_version": model_version,
            "details": json.dumps(details, sort_keys=True, default=str) if details else None,
        }
        with self.db.lock:
            self.db.conn.execute("BEGIN IMMEDIATE")
            try:
                last = self.db.conn.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
                if last:
                    prev = last["hash"]
                else:
                    anchor = self.db.conn.execute("SELECT anchor_hash FROM audit_anchor WHERE id = 1").fetchone()
                    prev = anchor["anchor_hash"] if anchor else GENESIS
                h = compute_hash(row, prev)
                cols = ", ".join([*FIELDS, "prev_hash", "hash"])
                marks = ", ".join(["?"] * (len(FIELDS) + 2))
                # Justified exception (bandit B608 / ruff S608): SQL identifiers come from a hard-coded list (fixed column names); values are bound parameters.
                self.db.conn.execute(f"INSERT INTO audit_log ({cols}) VALUES ({marks})", [row[k] for k in FIELDS] + [prev, h])  # noqa: S608  # nosec B608
                self.db.conn.execute("COMMIT")
            except Exception:
                self.db.conn.execute("ROLLBACK")
                raise
        return h

    def verify(self) -> VerifyResult:
        anchor = self.db.query("SELECT anchor_hash FROM audit_anchor WHERE id = 1")
        prev = anchor[0]["anchor_hash"] if anchor else GENESIS
        rows = self.db.query("SELECT * FROM audit_log ORDER BY id ASC")
        for r in rows:
            d = dict(r)
            if d["prev_hash"] != prev:
                return VerifyResult(False, len(rows), d["id"], f"row {d['id']}: prev_hash does not match previous row (deletion/insertion?)")
            if compute_hash(d, prev) != d["hash"]:
                return VerifyResult(False, len(rows), d["id"], f"row {d['id']}: content hash mismatch (row was modified)")
            prev = d["hash"]
        return VerifyResult(True, len(rows), None, f"OK: {len(rows)} rows verified")

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))]
