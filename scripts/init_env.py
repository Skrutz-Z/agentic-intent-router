"""Create .env from .env.example with freshly generated random API keys (never overwrites).

Usage: python scripts/init_env.py
"""

from __future__ import annotations

import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    env = ROOT / ".env"
    if env.exists():
        print(".env already exists; leaving it untouched.")
        return 0
    template = (ROOT / ".env.example").read_text(encoding="utf-8")
    user_key, reviewer_key = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    text = template.replace("demo-user:REPLACE_WITH_RANDOM_KEY", f"demo-user:{user_key}").replace(
        "demo-reviewer:REPLACE_WITH_RANDOM_KEY", f"demo-reviewer:{reviewer_key}"
    )
    env.write_text(text, encoding="utf-8")
    print("Created .env with new random keys (shown once; also stored in .env, which is gitignored):")
    print(f"  user key:     {user_key}")
    print(f"  reviewer key: {reviewer_key}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
