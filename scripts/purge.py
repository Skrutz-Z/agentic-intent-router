"""Retention purge: delete records older than retention.days (config.yaml).

The audit log stays verifiable: the hash of the last purged row becomes the chain
anchor, and a `retention_purge` event is appended.

Usage: python scripts/purge.py [--days N] [--db PATH] [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.audit import AuditLog, utcnow
from app.config import load_settings
from app.storage import Database


def purge(db: Database, days: int, dry_run: bool = False) -> dict[str, int]:
    cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="microseconds")
    counts: dict[str, int] = {}
    tables = ["requests", "reviews", "labelled_examples", "outbox", "pending_clarifications"]
    with db.lock:
        for t in tables:
            # Justified exception (bandit B608 / ruff S608): SQL identifiers come from a hard-coded list (fixed table names); values are bound parameters.
            counts[t] = db.conn.execute(f"SELECT COUNT(*) FROM {t} WHERE ts < ?", (cutoff,)).fetchone()[0]  # noqa: S608  # nosec B608
        last = db.conn.execute("SELECT id, hash FROM audit_log WHERE ts < ? ORDER BY id DESC LIMIT 1", (cutoff,)).fetchone()
        counts["audit_log"] = db.conn.execute("SELECT COUNT(*) FROM audit_log WHERE ts < ?", (cutoff,)).fetchone()[0]
        if dry_run:
            return counts
        db.conn.execute("BEGIN IMMEDIATE")
        try:
            for t in tables:
                # Justified exception (bandit B608 / ruff S608): SQL identifiers come from a hard-coded list (fixed table names); values are bound parameters.
                db.conn.execute(f"DELETE FROM {t} WHERE ts < ?", (cutoff,))  # noqa: S608  # nosec B608
            if last:
                db.conn.execute("UPDATE audit_maintenance SET allow_delete = 1 WHERE id = 1")
                db.conn.execute("DELETE FROM audit_log WHERE id <= ?", (last["id"],))
                db.conn.execute("UPDATE audit_maintenance SET allow_delete = 0 WHERE id = 1")
                db.conn.execute(
                    "INSERT INTO audit_anchor (id, anchor_hash, purged_through_id, ts) VALUES (1, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET anchor_hash = excluded.anchor_hash, purged_through_id = excluded.purged_through_id, ts = excluded.ts",
                    (last["hash"], last["id"], utcnow()),
                )
            db.conn.execute("COMMIT")
        except Exception:
            db.conn.execute("ROLLBACK")
            raise
    AuditLog(db).append("retention_purge", details={"days": days, "cutoff": cutoff, "deleted": counts})
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, help="override retention.days")
    parser.add_argument("--db", help="database path")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    settings = load_settings()
    days = args.days or settings.config.retention.days
    db = Database(args.db or settings.path(settings.config.app.db_path))
    counts = purge(db, days, args.dry_run)
    print(("Would delete: " if args.dry_run else "Deleted: ") + ", ".join(f"{k}={v}" for k, v in counts.items()))
    print(AuditLog(db).verify().message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
