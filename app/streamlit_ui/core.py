"""Shared Streamlit plumbing: the cached backend, branding, theme CSS, background and identity.

Compliance: provider keys live ONLY in st.session_state for the browser session. They are passed per
call into the shared service (which registers them with the log scrubber) and are never written to
st.secrets, disk, logs, the audit log, exceptions or analytics. Usage stats are off in config.toml.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import streamlit as st

from app.branding import brand_path, logos
from app.providers.secrets import install_log_scrubber

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "static"
CSS = Path(__file__).with_name("theme.css")
KEY_STATE = "provider_key"  # the ONLY place a provider key is held (session memory)


@st.cache_resource(show_spinner="Starting the intent router…")
def get_container() -> Any:
    """One backend per server process (shared database, models loaded once)."""
    install_log_scrubber()
    from app.container import build_container

    return build_container()


def brand() -> Any:
    return get_container().settings.config.branding


def page_icon() -> str:
    icon = brand_path("icon.png")
    return str(icon) if icon else str(STATIC / "favicon.png")


def logo() -> None:
    """Official logo via st.logo when supplied; otherwise a plain text wordmark placeholder (no invented mark)."""
    b = brand()
    name = logos().get("dark")
    path = brand_path(name) if name else None
    if path:
        st.logo(str(path), size="large")
        st.sidebar.markdown(f'<p class="mb-kicker">{_esc(b.product)}</p>', unsafe_allow_html=True)  # static brand string
    else:
        st.sidebar.markdown(
            f'<div class="mb-wordmark" role="img" aria-label="{_esc(b.logo_alt)}">{_esc(b.name)}</div><div class="mb-kicker">{_esc(b.product)}</div>',
            unsafe_allow_html=True,  # static, escaped brand strings only; never user or model text
        )


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


_BG_IMAGE = 'image-set(url("/app/static/ribbon-bg@1x.webp") 1x, url("/app/static/ribbon-bg@2x.webp") 2x) center bottom / cover fixed no-repeat'


def _background(scrim: str) -> str:
    return f'[data-testid="stApp"]{{background:{scrim},{_BG_IMAGE},#071629;}}'


def inject_css(background: bool) -> None:
    """Theme CSS once per run, plus the still ribbon background (light navy scrim; text gets its own panels)."""
    css = CSS.read_text(encoding="utf-8")
    if background and (STATIC / "ribbon-bg@1x.webp").exists():
        # welcome look: light scrim so the ribbons read across the page
        css += "\n" + _background("linear-gradient(180deg, rgba(7,22,41,.50) 0%, rgba(7,22,41,.28) 45%, rgba(7,22,41,.42) 100%)")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)  # our own static stylesheet


def quiet_background() -> None:
    """Reading pages (an active chat, Review, Audit): the ribbons drop to a faint hint so replies have a calm
    backdrop. Emitted after inject_css, so this later rule wins."""
    if st.session_state.get("ribbons", True) and (STATIC / "ribbon-bg@1x.webp").exists():  # honours the sidebar toggle
        st.markdown(f"<style>{_background('linear-gradient(rgba(7,22,41,.93), rgba(7,22,41,.93))')}</style>", unsafe_allow_html=True)


def user_id() -> str:
    """Pseudonymous id for the audit log: a hash of the viewer's email, never the email itself."""
    email = viewer_email()
    return "streamlit:" + (hashlib.sha256(email.lower().encode()).hexdigest()[:12] if email else "demo")


def viewer_email() -> str | None:
    try:
        email = st.user.get("email") if hasattr(st, "user") else None
    except Exception:
        email = None
    return str(email) if email else None


def can_review() -> bool:
    """REVIEWER_EMAILS (app secret / env) limits who may approve. Unset = every allowed viewer (demo)."""
    allowed = {e.strip().lower() for e in os.environ.get("REVIEWER_EMAILS", "").split(",") if e.strip()}
    if not allowed:
        return True
    email = viewer_email()
    return bool(email and email.lower() in allowed)


def reviewer_name() -> str:
    return user_id().replace("streamlit:", "reviewer:")


def demo_note() -> None:
    st.caption("Demo mode: the review queue and audit log reset when the app restarts.")
