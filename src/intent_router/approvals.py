"""Human-in-the-loop approval queue, stored in SQLite (standard library only).

Compliance properties:
- An action that needs approval is never executed until a person approves it.
- Separation of duties: the requester can never approve their own request.
- Each request is decided once; decisions record who, when and why.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

_SCHEMA = """
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    requester TEXT NOT NULL,
    intent TEXT NOT NULL,
    slots TEXT NOT NULL,
    reasons TEXT NOT NULL,
    approver_role TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    decided_by TEXT,
    decided_at TEXT,
    note TEXT
)
"""


@dataclass
class Approval:
    id: int
    created_at: str
    requester: str
    intent: str
    slots: dict
    reasons: list[str]
    approver_role: str | None
    status: str
    decided_by: str | None
    decided_at: str | None
    note: str | None


class ApprovalQueue:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute(_SCHEMA)
        self.db.commit()

    def _row(self, row) -> Approval:
        r = list(row)
        r[4], r[5] = json.loads(r[4]), json.loads(r[5])
        return Approval(*r)

    def create(
        self,
        requester: str,
        intent: str,
        slots: dict,
        reasons: list[str],
        approver_role: str | None = None,
    ) -> int:
        cur = self.db.execute(
            "INSERT INTO approvals (created_at, requester, intent, slots, reasons, approver_role)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (_now(), requester, intent, json.dumps(slots), json.dumps(reasons), approver_role),
        )
        self.db.commit()
        return int(cur.lastrowid)

    def get(self, approval_id: int) -> Approval:
        row = self.db.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        if row is None:
            raise KeyError(f"no approval with id {approval_id}")
        return self._row(row)

    def list(self, status: str | None = "pending") -> list[Approval]:
        if status is None:
            rows = self.db.execute("SELECT * FROM approvals ORDER BY id").fetchall()
        else:
            rows = self.db.execute(
                "SELECT * FROM approvals WHERE status = ? ORDER BY id", (status,)
            ).fetchall()
        return [self._row(r) for r in rows]

    def decide(self, approval_id: int, approver: str, approve: bool, note: str = "") -> Approval:
        a = self.get(approval_id)
        if a.status != "pending":
            raise ValueError(f"approval {approval_id} is already {a.status}")
        if approver.strip().lower() == a.requester.strip().lower():
            raise PermissionError(
                "separation of duties: requesters cannot approve their own request"
            )
        status = "approved" if approve else "rejected"
        self.db.execute(
            "UPDATE approvals SET status = ?, decided_by = ?, decided_at = ?, note = ?"
            " WHERE id = ?",
            (status, approver, _now(), note, approval_id),
        )
        self.db.commit()
        return self.get(approval_id)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
