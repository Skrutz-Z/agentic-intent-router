"""Review page: mirrors /review. Metrics, filters and Approve / Edit / Reject on queued items."""

from __future__ import annotations

import streamlit as st

from app.streamlit_ui import cards, core

c = core.get_container()
core.quiet_background()

st.markdown('<p class="mb-kicker">Human in the loop</p>', unsafe_allow_html=True)
st.title("Review queue")
core.demo_note()
if not core.can_review():
    st.info("You can see the queue, but only reviewers listed by the app owner can decide.")

m = c.orchestrator.metrics()
cols = st.columns(5)
cols[0].metric("Pending reviews", m["pending_reviews"])
cols[1].metric("Requests", m["requests_total"])
cols[2].metric("Follow-up rate", f"{m['follow_up_rate']:.1%}")
cols[3].metric("Escalation rate", f"{m['escalation_rate']:.1%}")
cols[4].metric("Routing p50", f"{m['latency_p50_ms']} ms")

status = st.segmented_control(
    "Show", ["pending", "approved", "edited", "rejected", "all"], default="pending", format_func=str.capitalize, key="review_filter"
)
items = c.reviews.list(None if status in (None, "all") else status)
if not items:
    st.success(f"Nothing {status or 'pending'} right now. Actions, risky requests and suspected injections land here for a human decision.")
for r in items:
    cards.approval_card(r["id"], key=f"rev{r['id']}", show_request=True)
