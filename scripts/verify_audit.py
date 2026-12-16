"""Verify the audit log hash chain. Exit code 0 = intact, 1 = tampering detected.

Usage: python scripts/verify_audit.py [--db data/intent_router.db]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.audit import AuditLog
from app.config import load_settings
from app.storage import Database


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", help="SQLite database path (default from config.yaml)")
    args = parser.parse_args(argv)
    settings = load_settings()
    db_path = args.db or str(settings.path(settings.config.app.db_path))
    if not Path(db_path).exists():
        print(f"No database at {db_path}")
        return 1
    result = AuditLog(Database(db_path)).verify()
    print(("PASS " if result.ok else "FAIL ") + result.message)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
