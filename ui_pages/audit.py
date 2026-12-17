"""Audit page: verify the hash-chained audit log and show the latest (redacted) records."""

from __future__ import annotations

import json

import streamlit as st

from app.streamlit_ui import core

c = core.get_container()
core.quiet_background()

st.markdown('<p class="mb-kicker">Compliance</p>', unsafe_allow_html=True)
st.title("Audit log")
st.markdown("Every request, answer and reviewer decision is appended to a hash chain. Editing or deleting any row breaks the chain.")
core.demo_note()
if not core.reviewer_gate("audit log"):
    st.stop()

if st.button("Verify hash chain", type="primary", icon=":material/verified_user:"):
    res = c.audit.verify()
    (st.success if res.ok else st.error)(f"{'Chain intact' if res.ok else 'Tampering detected'}: {res.message}")

rows = c.db.query("SELECT id, ts, event, request_id, intents, route, hitl_decision, model FROM audit_log ORDER BY id DESC LIMIT 50")
if rows:
    st.dataframe(
        [{**dict(r), "intents": ", ".join(json.loads(r["intents"] or "[]"))} for r in rows],
        hide_index=True,
        use_container_width=True,
    )
