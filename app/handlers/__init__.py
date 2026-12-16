"""Handlers: one module per intent. Importing this package registers them all."""

from app.handlers import (  # noqa: F401
    answer_question,
    complaint_escalation,
    create_task,
    data_lookup,
    draft_email,
    extract_info,
    general_chat,
    general_fallback,
    generic,
    schedule_meeting,
    summarize_text,
    translate_text,
)
from app.handlers.base import HANDLERS, HandlerContext

__all__ = ["HANDLERS", "HandlerContext"]
