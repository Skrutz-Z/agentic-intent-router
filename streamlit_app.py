"""Momentuum blue · Intent Router: Streamlit demo front end.

Run locally:  streamlit run streamlit_app.py
It calls the same backend in-process (app.chat.service / ChatOrchestrator); no FastAPI server needed.
Provider keys live only in st.session_state for this browser session.
"""

from __future__ import annotations

import streamlit as st

from app.chat import service
from app.config import load_settings
from app.providers import ProviderError, enabled_specs
from app.streamlit_ui import core

b = load_settings().config.branding  # cheap: page config must come before anything renders
st.set_page_config(page_title=b.title, page_icon=core.page_icon(), layout="wide", initial_sidebar_state="auto")
c = core.get_container()

ss = st.session_state
ss.setdefault("chat", [])
ss.setdefault("models", [])
ss.setdefault("redact_pii", True)
ss.setdefault("ribbons", True)
ss.setdefault(core.KEY_STATE, "")

core.inject_css(background=ss.ribbons)
core.logo()

# ---------------------------------------------------------------- sidebar: provider, key, model, privacy
conf = c.settings.config
specs = enabled_specs(conf.providers.enabled, conf.providers.enable_mock_provider)
labels = {s.id: s.label for s in specs}

with st.sidebar:
    st.markdown('<p class="mb-kicker">Model provider</p>', unsafe_allow_html=True)
    provider = st.selectbox("Provider", options=list(labels), format_func=labels.get, key="provider", on_change=lambda: ss.update(models=[]))
    spec = next(s for s in specs if s.id == provider)
    if spec.user_base_url:
        st.text_input(
            "Base URL", key="base_url", placeholder="https://your-endpoint.example.com/v1", help="Must speak the OpenAI Chat Completions API."
        )
    if spec.needs_key or spec.user_base_url:
        st.text_input(
            f"{spec.label} API key" if spec.needs_key else "API key (optional)",
            type="password",
            key=core.KEY_STATE,
            placeholder=spec.key_hint or "Paste your key",
            help="Kept only in this browser session's memory. Never stored, logged or shared.",
        )
    key = ss.get(core.KEY_STATE) or None
    base_url = ss.get("base_url") if spec.user_base_url else None

    col1, col2 = st.columns(2)
    if col1.button("Test key", use_container_width=True, disabled=spec.needs_key and not key):
        res = service.test_key(c, provider, key, base_url, ss.get("model"))
        if res.get("ok"):
            st.success(f"Key works · {res.get('models') or '?'} models · {res['latency_ms']} ms")
        else:
            st.error(res["error"]["message"])
    if col2.button("Load models", use_container_width=True, disabled=spec.needs_key and not key):
        try:
            ss.models = [m["id"] for m in service.list_models(c, provider, key, base_url, ss.setdefault("prices", {}))["models"]]
        except ProviderError as exc:  # messages are user-safe and already scrubbed of keys
            st.error(exc.user_message)

    if ss.models:
        st.selectbox("Chat model", ss.models, key="model")
        st.selectbox("Router model", ["Same as chat model", *ss.models], key="router_model", help="Used only when the fast matcher is unsure.")
    else:
        st.text_input("Chat model", key="model", placeholder="Load models, or type a model ID")

    st.markdown('<p class="mb-kicker">Privacy and display</p>', unsafe_allow_html=True)
    st.toggle(
        "Redact personal data before sending",
        key="redact_pii",
        help="Emails, phone numbers, card numbers and similar become placeholders before the text reaches the provider.",
    )
    st.toggle("Ribbon background", key="ribbons")
    if st.button("New chat", icon=":material/edit_square:", use_container_width=True, type="primary"):
        ss.chat = []
        ss.pop("conv_id", None)
        st.rerun()
    core.demo_note()
    st.markdown(f'<p class="mb-footer">{core._esc(b.footer)}</p>', unsafe_allow_html=True)

pages = [
    st.Page("ui_pages/chat.py", title="Chat", icon=":material/chat:", default=True),
    st.Page("ui_pages/review.py", title="Review", icon=":material/fact_check:", url_path="review"),
    st.Page("ui_pages/audit.py", title="Audit", icon=":material/verified_user:", url_path="audit"),
]
st.navigation(pages, position="top").run()
