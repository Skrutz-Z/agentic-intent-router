"""Demo: show that the audit log is append-only and that tampering is detected.

Works on a COPY of the live database (.cache/tamper-demo.db). The real audit log is never modified.

Usage: python scripts/demo_tamper.py [--db data/intent_router.db]
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.audit import AuditLog  # noqa: E402
from app.config import load_settings  # noqa: E402
from app.storage import Database  # noqa: E402


def _verify(path: Path) -> bool:
    result = AuditLog(Database(str(path))).verify()
    print(("   PASS " if result.ok else "   FAIL ") + result.message)
    return result.ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", help="live SQLite database (default from config.yaml)")
    parser.add_argument("--copy", help="where to write the throwaway copy (default .cache/tamper-demo.db)")
    args = parser.parse_args(argv)
    settings = load_settings()
    live = Path(args.db or settings.path(settings.config.app.db_path))
    if not live.exists():
        print(f"No database at {live}. Send a few requests first.")
        return 1
    copy = Path(args.copy) if args.copy else ROOT / ".cache" / "tamper-demo.db"
    copy.parent.mkdir(exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        Path(f"{copy}{suffix}").unlink(missing_ok=True)

    # 1. Consistent snapshot of the live DB (SQLite backup API; safe while the server runs).
    src, dst = sqlite3.connect(f"{live.resolve().as_uri()}?mode=ro", uri=True), sqlite3.connect(copy)
    with dst:
        src.backup(dst)
    src.close()
    rows = dst.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    if rows < 2:
        dst.close()
        print("Need at least 2 audit rows. Send a few requests first.")
        return 1
    target = dst.execute("SELECT id, event, redacted_input FROM audit_log ORDER BY id LIMIT 1 OFFSET ?", (rows // 2,)).fetchone()
    print(f"Working on a copy of the audit log ({rows} rows): {copy}")
    print("The live database is not touched.\n")

    print("1) Verify the untouched copy:")
    _verify(copy)

    print(f"\n2) Try to edit audit row {target[0]} with plain SQL:")
    try:
        with dst:
            dst.execute("UPDATE audit_log SET redacted_input = 'nothing to see here' WHERE id = ?", (target[0],))
        print("   (unexpected) update succeeded")
    except sqlite3.DatabaseError as exc:
        print(f"   BLOCKED by the database: {exc}")

    print(f"\n3) Simulate an attacker with full DB access: drop the triggers and rewrite row {target[0]}")
    print(f"   before: event={target[1]!r} input={str(target[2])[:60]!r}")
    with dst:
        dst.execute("DROP TRIGGER audit_no_update")
        dst.execute("UPDATE audit_log SET redacted_input = 'nothing to see here' WHERE id = ?", (target[0],))
    dst.close()
    print("   after:  input='nothing to see here'")

    print("\n4) Verify the tampered copy:")
    detected = not _verify(copy)
    print("\nResult: tampering " + ("DETECTED. The hash chain pinpoints the modified row." if detected else "NOT detected (unexpected)."))
    return 0 if detected else 1


if __name__ == "__main__":
    raise SystemExit(main())
