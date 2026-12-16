from __future__ import annotations

from typing import Any

from app.handlers.base import HandlerContext, register
from app.models import HandlerResult
from app.registry import IntentSpec

_TABLES = {"order": "orders", "ticket": "tickets", "inventory": "inventory"}


@register("data_lookup")
def handle(spec: IntentSpec, slots: dict[str, Any], clause: str, ctx: HandlerContext) -> HandlerResult:
    record_id = str(slots.get("record_id") or "").strip()
    rtype = str(slots.get("record_type") or "auto")
    if not record_id:
        return HandlerResult(intent=spec.name, output="Which order number, ticket id or SKU should I look up?")
    tables = [_TABLES[rtype]] if rtype in _TABLES else list(_TABLES.values())
    for table in tables:
        rec = ctx.demo_data.get(table, {}).get(record_id)
        if rec:
            details = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in rec.items())
            label = table.rstrip("s") if table != "inventory" else "SKU"
            return HandlerResult(
                intent=spec.name,
                output=f"{label.capitalize()} {record_id}: {details}.",
                data={"record": rec, "table": table, "source": "demo dataset"},
                assumptions=["Looked up in the demo dataset (no live systems connected)."],
            )
    return HandlerResult(
        intent=spec.name,
        output=f"I couldn't find {record_id} in the demo records. Double-check the number, or ask support to search live systems.",
        data={"record": None},
    )
