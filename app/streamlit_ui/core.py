"""Shared Streamlit plumbing: the cached backend, branding, theme CSS, background and identity.

Compliance: provider keys live ONLY in st.session_state for the browser session. They are passed per
call into the shared service (which registers them with the log scrubber) and are never written to
st.secrets, disk, logs, the audit log, exceptions or analytics. Usage stats are off in config.toml.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import time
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


# ---------------------------------------------------------------- reviewer passcode (public app)
# The app is public, so approving, rejecting and reading the queue / audit log need a passcode the owner sets
# as REVIEWER_PASSCODE in Streamlit secrets. Compared in constant time; 5 wrong tries lock the session.
# Fail closed: no passcode configured (or a weak one) means nobody can review from this deployment.
REVIEWER_STATE = "reviewer_unlocked"
REVIEWER_FAILS = "reviewer_failed_tries"
MAX_PASSCODE_TRIES = 5
MIN_PASSCODE_LEN = 12


def reviewer_passcode() -> str | None:
    """REVIEWER_PASSCODE from st.secrets (Community Cloud), else the environment (local runs). Never logged."""
    value: Any = None
    try:
        value = st.secrets.get("REVIEWER_PASSCODE")
    except Exception:  # no secrets file at all
        value = None
    value = value or os.environ.get("REVIEWER_PASSCODE")
    return str(value) if value and len(str(value)) >= MIN_PASSCODE_LEN else None


def can_review() -> bool:
    return bool(st.session_state.get(REVIEWER_STATE)) and reviewer_passcode() is not None


def reviewer_locked_out() -> bool:
    return int(st.session_state.get(REVIEWER_FAILS, 0)) >= MAX_PASSCODE_TRIES


def check_passcode(entered: str) -> bool:
    """One attempt. Returns True and unlocks the session on a match; counts the failure otherwise."""
    expected = reviewer_passcode()
    if expected is None or reviewer_locked_out():
        return False
    ok = hmac.compare_digest(entered.encode("utf-8"), expected.encode("utf-8"))
    if ok:
        st.session_state[REVIEWER_STATE] = True
        st.session_state[REVIEWER_FAILS] = 0
    else:
        st.session_state[REVIEWER_FAILS] = int(st.session_state.get(REVIEWER_FAILS, 0)) + 1
    return ok


def reviewer_gate(what: str) -> bool:
    """Render the sign-in form unless this session is already a reviewer. Returns True when access is granted."""
    if can_review():
        if st.button("Lock reviewer access", icon=":material/lock:", key=f"lock_{what}"):
            st.session_state[REVIEWER_STATE] = False
            st.rerun()
        return True
    if reviewer_passcode() is None:
        st.info(f"The {what} is for reviewers only, and reviewer access isn't set up on this deployment.")
        return False
    if reviewer_locked_out():
        st.error("Too many wrong passcodes. Reviewer access is locked for this session.")
        return False
    st.info(f"The {what} is for reviewers only. Anyone can chat; approvals wait here for a reviewer.")
    with st.form(f"passcode_{what}", clear_on_submit=True, border=True):
        entered = st.text_input("Reviewer passcode", type="password", key=f"passcode_input_{what}")
        submitted = st.form_submit_button("Unlock", type="primary", icon=":material/lock_open:")
    if submitted:
        if check_passcode(entered or ""):
            st.rerun()
        left = MAX_PASSCODE_TRIES - int(st.session_state.get(REVIEWER_FAILS, 0))
        if left > 0:
            st.error(f"That passcode isn't right. {left} {'try' if left == 1 else 'tries'} left.")
        else:
            st.error("Too many wrong passcodes. Reviewer access is locked for this session.")
    return False


# ---------------------------------------------------------------- per-session rate limit
RATE_STATE = "sent_at"


def rate_limit() -> tuple[int, int]:
    """(messages, window seconds). Defaults 20 per 10 minutes; RATE_LIMIT_MESSAGES / RATE_LIMIT_WINDOW_S override."""
    return int(os.environ.get("RATE_LIMIT_MESSAGES", "20")), int(os.environ.get("RATE_LIMIT_WINDOW_S", "600"))


def rate_check(now: float | None = None) -> int:
    """0 if this session may send now, else seconds until the oldest message in the window expires."""
    limit, window = rate_limit()
    now = time.time() if now is None else now
    sent = [t for t in st.session_state.get(RATE_STATE, []) if now - t < window]
    st.session_state[RATE_STATE] = sent
    return 0 if len(sent) < limit else max(1, int(window - (now - sent[0])) + 1)


def rate_record(now: float | None = None) -> None:
    st.session_state.setdefault(RATE_STATE, []).append(time.time() if now is None else now)


def reviewer_name() -> str:
    return user_id().replace("streamlit:", "reviewer:")


def demo_note() -> None:
    st.caption("Demo mode: the review queue and audit log reset when the app restarts.")
