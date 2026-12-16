"""Export reviewer-labelled examples as YAML suggestions for intents.yaml.

Reviewer corrections are stored (redacted) in labelled_examples. A maintainer reviews this
output and copies good examples into app/registry/intents.yaml.

Usage: python scripts/export_labels.py [--out eval/labelled_suggestions.yaml]
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import load_settings
from app.storage import Database


def export(db: Database) -> dict[str, list[str]]:
    rows = db.query("SELECT text, intent, label FROM labelled_examples WHERE label IN ('confirmed', 'corrected') ORDER BY id")
    out: dict[str, list[str]] = defaultdict(list)
    for r in rows:
        first_line = r["text"].split("\n", 1)[0][:200]
        if first_line not in out[r["intent"]]:
            out[r["intent"]].append(first_line)
    return dict(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="eval/labelled_suggestions.yaml")
    parser.add_argument("--db")
    args = parser.parse_args(argv)
    settings = load_settings()
    db = Database(args.db or settings.path(settings.config.app.db_path))
    data = export(db)
    Path(args.out).write_text(yaml.safe_dump({"suggested_examples": data}, sort_keys=True, allow_unicode=True), encoding="utf-8")
    print(f"Wrote {sum(len(v) for v in data.values())} examples for {len(data)} intents to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
