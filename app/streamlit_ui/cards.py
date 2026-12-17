"""HITL approval card shared by the chat page and the Review page. The database is the source of truth,
so a decision taken on one page shows on the other."""

from __future__ import annotations

from typing import Any

import streamlit as st

from app.hitl import ReviewError
from app.streamlit_ui import core

REASON = {
    "side_effects": "takes an action",
    "high_risk": "high risk",
    "injection_suspected": "possible prompt injection",
    "policy_escalation": "policy rule",
    "output_guard": "answer withheld",
    "low_confidence": "low confidence",
    "llm_unavailable": "model offline",
}
ACTION = {
    "send_email": "Send email",
    "create_task": "Create task",
    "create_calendar_event": "Create calendar event",
    "escalate_ticket": "Escalate ticket",
}


def approval_card(review_id: int, key: str, show_request: bool = False) -> None:
    c = core.get_container()
    try:
        r: dict[str, Any] = c.reviews.get(review_id)
    except ReviewError:
        st.warning(f"Review #{review_id} is no longer available (the demo database resets on restart).")
        return
    p = r["proposed"]
    injection = "injection_suspected" in r["reasons"]
    with st.container(border=True, key=f"mbcard-{key}"):
        badges = " ".join(f":{'red' if x == 'injection_suspected' else 'orange'}-badge[{REASON.get(x, x)}]" for x in r["reasons"])
        title = "Held for security review" if injection else "Waiting for approval"
        st.markdown(f"**{title}** · #{review_id} {badges}")
        if show_request:
            st.caption(
                f"{r['ts'][:19].replace('T', ' ')} · {' + '.join(p.get('intents') or []) or 'no intent'} · confidence {float(p.get('confidence') or 0):.0%}"
            )
            st.markdown("**Request (redacted)**")
            st.text(p.get("redacted_input", ""))
            if p.get("message") and r["status"] == "pending":
                st.markdown("**Proposed**")
                st.text(p["message"])
        for a in p.get("actions") or []:
            fields = " · ".join(f"{k.replace('_', ' ')}: {v}" for k, v in (a.get("payload") or {}).items() if k != "body")
            st.markdown(f"**{ACTION.get(a.get('type'), a.get('type'))}** _(mocked: nothing leaves this app)_  \n{fields}")

        if r["status"] != "pending":
            icon = ":material/cancel:" if r["status"] == "rejected" else ":material/check_circle:"
            st.markdown(f"{icon} **{r['status'].capitalize()}**" + (f" · “{r['decision_reason']}”" if r.get("decision_reason") else ""))
            if show_request and r.get("final_response"):
                st.text(r["final_response"])
            return
        if not core.can_review():
            st.markdown(":material/hourglass_top: **Waiting for reviewer**")
            st.caption("Nothing runs until a reviewer approves it in the Review page.")
            return

        mode = st.session_state.get(f"{key}_mode", "idle")
        if mode == "edit":
            edited = st.text_area("Edit the proposal before approving", value=p.get("message", ""), key=f"{key}_edit")
            a, b = st.columns(2)
            if a.button("Save and approve", key=f"{key}_save", type="primary", disabled=not edited.strip()):
                _decide(review_id, key, "edit", edited=edited)
            if b.button("Cancel", key=f"{key}_cancel_e"):
                st.session_state[f"{key}_mode"] = "idle"
                st.rerun()
        elif mode == "reject":
            reason = st.text_input("Why are you rejecting this? (recorded in the audit log)", key=f"{key}_reason")
            a, b = st.columns(2)
            if a.button("Confirm reject", key=f"{key}_confirm", type="primary", disabled=not reason.strip()):
                _decide(review_id, key, "reject", reason=reason)
            if b.button("Cancel", key=f"{key}_cancel_r"):
                st.session_state[f"{key}_mode"] = "idle"
                st.rerun()
        else:
            a, b, d = st.columns(3)
            if a.button("Approve", key=f"{key}_approve", type="primary", icon=":material/check:", use_container_width=True):
                _decide(review_id, key, "approve")
            if not injection and b.button("Edit", key=f"{key}_editbtn", icon=":material/edit:", use_container_width=True):
                st.session_state[f"{key}_mode"] = "edit"
                st.rerun()
            if d.button("Reject", key=f"{key}_reject", icon=":material/close:", use_container_width=True):
                st.session_state[f"{key}_mode"] = "reject"
                st.rerun()


def _decide(review_id: int, key: str, action: str, edited: str | None = None, reason: str | None = None) -> None:
    if not core.can_review():  # re-checked at decision time, not only when the buttons were drawn
        st.error("Reviewer access is required to decide.")
        return
    try:
        core.get_container().reviews.decide(review_id, core.reviewer_name(), action, edited, reason)
    except ReviewError as exc:
        st.error(str(exc))
        return
    st.session_state[f"{key}_mode"] = "idle"
    st.toast("Rejected. Nothing will run." if action == "reject" else "Approved. The mocked action is in the audit log.")
    st.rerun()
