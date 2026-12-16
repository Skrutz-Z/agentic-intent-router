"""Human-in-the-loop review queue: approve / edit / reject, plus intent-label feedback."""

from __future__ import annotations

import json
from typing import Any

from app.audit import AuditLog, utcnow
from app.models import Status
from app.storage import Database


class ReviewError(ValueError):
    pass


class ReviewQueue:
    def __init__(self, db: Database, audit: AuditLog, intent_names: list[str] | None = None) -> None:
        self.db = db
        self.audit = audit
        self.intent_names = set(intent_names or [])

    def enqueue(self, request_id: str, reasons: list[str], proposed: dict[str, Any]) -> int:
        cur = self.db.execute(
            "INSERT INTO reviews (ts, request_id, reasons, status, proposed) VALUES (?, ?, ?, 'pending', ?)",
            (utcnow(), request_id, json.dumps(reasons), json.dumps(proposed, default=str)),
        )
        return int(cur.lastrowid or 0)

    def _row(self, review_id: int) -> dict[str, Any]:
        rows = self.db.query("SELECT * FROM reviews WHERE id = ?", (review_id,))
        if not rows:
            raise ReviewError("review not found")
        d = dict(rows[0])
        d["reasons"] = json.loads(d["reasons"])
        d["proposed"] = json.loads(d["proposed"])
        return d

    def get(self, review_id: int) -> dict[str, Any]:
        return self._row(review_id)

    def list(self, status: str | None = "pending", limit: int = 100) -> list[dict[str, Any]]:
        if status:
            rows = self.db.query("SELECT id FROM reviews WHERE status = ? ORDER BY id DESC LIMIT ?", (status, limit))
        else:
            rows = self.db.query("SELECT id FROM reviews ORDER BY id DESC LIMIT ?", (limit,))
        return [self._row(r["id"]) for r in rows]

    def decide(self, review_id: int, reviewer: str, action: str, edited_response: str | None = None, reason: str | None = None) -> dict[str, Any]:
        review = self._row(review_id)
        if review["status"] != "pending":
            raise ReviewError(f"review already {review['status']}")
        proposed = review["proposed"]
        if action == "reject":
            if not reason:
                raise ReviewError("a reason is required to reject")
            final = f"A reviewer declined this request. Reason: {reason}"
            new_status = "rejected"
        elif action == "edit":
            if not edited_response:
                raise ReviewError("edited_response is required for edit")
            final = edited_response
            new_status = "edited"
        elif action == "approve":
            final = proposed.get("message", "")
            new_status = "approved"
        else:
            raise ReviewError("unknown action")

        executed: list[dict[str, Any]] = []
        if new_status in ("approved", "edited"):
            for act in proposed.get("actions", []):
                self.db.execute(
                    "INSERT INTO outbox (ts, request_id, review_id, action_type, payload, status) VALUES (?, ?, ?, ?, ?, 'executed (mock)')",
                    (utcnow(), review["request_id"], review_id, act.get("type", "unknown"), json.dumps(act.get("payload", {}), default=str)),
                )
                executed.append(act)
            if executed:
                final += "\n\n✔ Approved by a reviewer. Simulated action(s) executed: " + ", ".join(a.get("type", "?") for a in executed) + "."

        self.db.execute(
            "UPDATE reviews SET status = ?, final_response = ?, reviewer_id = ?, decision_reason = ?, decided_ts = ? WHERE id = ?",
            (new_status, final, reviewer, reason, utcnow(), review_id),
        )
        req = self.db.query("SELECT response FROM requests WHERE id = ?", (review["request_id"],))
        if req:
            resp = json.loads(req[0]["response"])
            resp.setdefault("initial_status", resp["status"])
            resp["status"] = Status.ANSWERED.value
            resp["message"] = final
            resp["review_outcome"] = new_status
            self.db.execute(
                "UPDATE requests SET status = ?, response = ? WHERE id = ?",
                (Status.ANSWERED.value, json.dumps(resp, default=str), review["request_id"]),
            )
        self.audit.append(
            "hitl_decision",
            request_id=review["request_id"],
            intents=proposed.get("intents"),
            confidence=proposed.get("confidence"),
            route=proposed.get("route"),
            hitl_decision=new_status,
            reviewer_id=reviewer,
            details={"review_id": review_id, "reason": reason, "executed_actions": [a.get("type") for a in executed]},
        )
        return self._row(review_id)

    def feedback(self, review_id: int, reviewer: str, label: str, corrected_intent: str | None = None) -> dict[str, Any]:
        review = self._row(review_id)
        if corrected_intent and self.intent_names and corrected_intent not in self.intent_names:
            raise ReviewError("unknown intent name")
        self.db.execute("UPDATE reviews SET label_feedback = ?, corrected_intent = ? WHERE id = ?", (label, corrected_intent, review_id))
        text = review["proposed"].get("redacted_input", "")
        predicted = (review["proposed"].get("intents") or ["?"])[0]
        intent = corrected_intent or predicted
        self.db.execute(
            "INSERT INTO labelled_examples (ts, request_id, text, intent, label, reviewer_id) VALUES (?, ?, ?, ?, ?, ?)",
            (
                utcnow(),
                review["request_id"],
                text,
                intent,
                "confirmed" if label == "up" else ("corrected" if corrected_intent else "rejected"),
                reviewer,
            ),
        )
        self.audit.append(
            "label_feedback",
            request_id=review["request_id"],
            intents=[intent],
            reviewer_id=reviewer,
            details={"review_id": review_id, "label": label, "predicted": predicted, "corrected": corrected_intent},
        )
        return self._row(review_id)
