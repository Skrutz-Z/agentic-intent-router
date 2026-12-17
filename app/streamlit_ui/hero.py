"""Welcome-screen hero: the animated ribbon banner (same RibbonBackground code, bundled with three.js
inline; no CDN) in a components iframe, or a static banner when the background is off."""

from __future__ import annotations

import functools
import json

import streamlit as st
import streamlit.components.v1 as components

from app.streamlit_ui import core

HERO = core.STATIC / "hero.html"
HEIGHT = 280


@functools.lru_cache(maxsize=1)
def _bundle() -> str | None:
    return HERO.read_text(encoding="utf-8") if HERO.exists() else None


def render(animated: bool) -> None:
    b = core.brand()
    html = _bundle() if animated else None
    if html:
        # Brand strings are passed as JSON data, not markup.
        cfg = json.dumps({"title": b.product, "brand": b.name, "kicker": b.name, "alt": b.logo_alt})
        components.html(html.replace("/*__HERO_CONFIG__*/{}", cfg), height=HEIGHT)
    else:
        st.markdown(
            f'<p class="mb-kicker">{core._esc(b.name)}</p><h1 style="font-family:\'Instrument Serif\',serif;font-weight:400;'
            f'font-size:3.2rem;line-height:1.05;margin:0">{core._esc(b.product)}</h1><span class="mb-rule"></span>',
            unsafe_allow_html=True,  # static, escaped brand strings
        )
