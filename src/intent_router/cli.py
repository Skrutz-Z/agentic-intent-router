"""Command-line interface.

intent-router chat                 interactive session (with approval commands)
intent-router route "text"         route one message and print JSON
intent-router eval                 run the evaluation suite
intent-router serve                start the HTTP API (needs the [api] extra)
"""

from __future__ import annotations

import argparse
import json
import shlex

from . import __version__
from .approvals import ApprovalQueue
from .audit import AuditLog
from .router import Router

HELP = """Commands:
  /user NAME            switch who is speaking (default: you@example.com)
  /approvals            list pending approvals
  /approve ID [note]    approve as the current user
  /reject ID [note]     reject as the current user
  /audit                verify the audit chain
  /quit                 exit
Anything else is sent to the router."""


def _router(args) -> Router:
    return Router.default(
        audit=AuditLog(args.audit) if args.audit else None,
        approvals=ApprovalQueue(args.db) if args.db else None,
    )


def chat(router: Router, user: str) -> None:
    print("Workplace assistant. Type /help for commands.\n")
    while True:
        try:
            line = input(f"[{user}] > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not line:
            continue
        if line.startswith("/"):
            cmd, *rest = shlex.split(line)
            if cmd in ("/quit", "/exit"):
                return
            if cmd == "/help":
                print(HELP)
            elif cmd == "/user" and rest:
                user = rest[0]
            elif cmd == "/approvals":
                pending = router.approvals.list()
                if not pending:
                    print("  no pending approvals")
                for a in pending:
                    print(f"  #{a.id} {a.intent} by {a.requester} -> {a.approver_role}: {a.slots}")
            elif cmd in ("/approve", "/reject") and rest:
                try:
                    r = router.decide_approval(
                        int(rest[0]), user, cmd == "/approve", " ".join(rest[1:])
                    )
                    print(f"  {r.status.value}: {r.message}")
                except (PermissionError, ValueError, KeyError) as e:
                    print(f"  error: {e}")
            elif cmd == "/audit":
                ok, bad = router.audit.verify()
                print(
                    f"  {len(router.audit.records)} records, chain "
                    + ("intact" if ok else f"BROKEN at record {bad}")
                )
            else:
                print(HELP)
            continue
        r = router.handle(line, user)
        tag = r.status.value + (f" · {r.intent}" if r.intent else "")
        print(f"  [{tag}] {r.message}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="intent-router",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--audit", help="audit log file (JSONL); default in memory")
    p.add_argument("--db", help="approvals SQLite file; default in memory")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("chat", help="interactive session")
    c.add_argument("--user", default="you@example.com")
    r = sub.add_parser("route", help="route one message, print JSON")
    r.add_argument("text")
    r.add_argument("--user", default="you@example.com")
    e = sub.add_parser("eval", help="run the evaluation suite")
    e.add_argument("--data", default=None, help="test cases JSONL (default: bundled)")
    e.add_argument("--out", default="results", help="where to write the report")
    s = sub.add_parser("serve", help="start the HTTP API")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    a = p.parse_args(argv)

    if a.cmd == "chat":
        chat(_router(a), a.user)
    elif a.cmd == "route":
        print(json.dumps(_router(a).handle(a.text, a.user).to_dict(), indent=2, default=str))
    elif a.cmd == "eval":
        from .evaluate import main as run_eval

        run_eval(a.data, a.out)
    elif a.cmd == "serve":
        import uvicorn

        from .api import create_app

        uvicorn.run(create_app(_router(a)), host=a.host, port=a.port)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
