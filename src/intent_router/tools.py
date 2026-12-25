"""Action handlers ("tools") the router can call once an intent is approved.

These are deterministic stand-ins for real systems (identity provider,
ticketing, calendar, finance). Each takes the filled slots and the requester
and returns a dict with at least a ``message``. Swap in real integrations by
registering functions with the same signature.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable

Tool = Callable[[dict, str], dict]


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}
        self._ids = itertools.count(1001)

    def register(self, name: str, fn: Tool) -> None:
        self._tools[name] = fn

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def run(self, name: str, slots: dict, requester: str) -> dict:
        if name not in self._tools:
            raise KeyError(f"no tool registered as {name}")
        return self._tools[name](slots, requester)

    def next_id(self, prefix: str) -> str:
        return f"{prefix}-{next(self._ids)}"


def default_tools() -> ToolRegistry:
    reg = ToolRegistry()

    def reset_password(s, user):
        return {
            "message": f"A password reset link for {s['system']} was sent to {user}. "
            "It expires in 30 minutes."
        }

    def request_software(s, user):
        ref = reg.next_id("SW")
        return {
            "ticket": ref,
            "message": f"{s['software']} will be installed on your laptop "
            f"within one business day ({ref}).",
        }

    def book_room(s, user):
        ref = reg.next_id("BK")
        room = s.get("room") or "the first free room"
        people = f" for {s['attendees']} people" if s.get("attendees") else ""
        return {
            "booking": ref,
            "message": f"Booked {room} on {s['date']} at {s['time']} "
            f"for {s['duration']} minutes{people} ({ref}).",
        }

    def report_incident(s, user):
        ref = reg.next_id("INC")
        return {
            "ticket": ref,
            "message": f"Incident {ref} opened for {s['system']} with {s['severity']} severity.",
        }

    def expense_refund(s, user):
        ref = reg.next_id("EXP")
        return {
            "claim": ref,
            "message": f"Expense claim {ref} for ${s['amount']:,.2f} "
            f"({s['category']}) submitted for payment.",
        }

    def access_request(s, user):
        ref = reg.next_id("ACC")
        days = s.get("duration_days") or 30
        return {
            "grant": ref,
            "message": f"Access to {s['system']} granted for {days} days ({ref}).",
        }

    def ticket_status(s, user):
        return {"message": f"{s['ticket_id']} is in progress and assigned to the service desk."}

    for name, fn in list(locals().items()):
        if callable(fn) and name not in ("reg",):
            reg.register(name, fn)
    return reg
