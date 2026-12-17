"""Chat page: streamed answers, the 'understood as' caption, one combined clarifying question with
suggestion buttons, and inline HITL cards."""

from __future__ import annotations

from collections.abc import Iterator

import streamlit as st

from app.chat import service
from app.chat.models import ChatRequest, ChatTurn
from app.streamlit_ui import cards, core, hero

c = core.get_container()
conf = c.settings.config
ss = st.session_state

EXAMPLES = [
    ("Two requests, one message", "Look up order 10234 and draft a short apology email to the customer about the delay"),
    ("Write code", "Write a Python function that returns the 3 most common words in a text"),
    ("Compare in a table", "Compare three team chat plans in a table: seats, price and support"),
    ("An action that needs approval", "Schedule a 30 minute meeting with the design team tomorrow at 3pm about the launch"),
]


def queue(text: str) -> None:
    ss.pending = text


def understood(meta: dict) -> str:
    if meta.get("route", "").startswith("blocked"):
        return "understood as: blocked (possible prompt injection)"
    names = " + ".join(i["label"] for i in meta.get("intents", [])) or "general"
    return f"understood as: {names} · {meta.get('confidence', 0):.0%}"


def usage_line(u: dict) -> str:
    s = f"{u['input_tokens']:,} in · {u['output_tokens']:,} out"
    return s + (f" · ${u['cost_usd']:.4f}" if u.get("cost_usd") is not None else "")


def render_reply(m: dict, idx: int, last: bool) -> None:
    if m.get("replaced") == "withheld":
        st.warning("The output check withheld this answer and sent it for review.")
    if m.get("content"):
        st.markdown(m["content"])  # Streamlit escapes raw HTML in model output
    if m.get("error"):
        st.error(m["error"]["message"])
    meta = m.get("meta")
    bits = [understood(meta)] if meta else []
    if m.get("usage") and (m["usage"]["input_tokens"] or m["usage"]["output_tokens"]):
        bits.append(usage_line(m["usage"]))
    if bits:
        st.caption("  ·  ".join(bits))
    if meta and meta.get("assumptions"):
        st.caption("Assumed: " + " ".join(meta["assumptions"]))
    if meta and meta.get("pii", {}).get("redacted"):
        p = meta["pii"]
        st.caption(("Redacted before sending: " if p["applied"] else "Sent unredacted (toggle off): ") + ", ".join(p["redacted"]))
    if m.get("approval") and m["approval"].get("review_id") is not None:
        cards.approval_card(m["approval"]["review_id"], key=f"chat{idx}")
    if last and m.get("clarify") and m["clarify"].get("options"):
        cols = st.columns(len(m["clarify"]["options"]))
        for col, opt in zip(cols, m["clarify"]["options"], strict=False):
            col.button(opt, key=f"chip{idx}{opt}", on_click=queue, args=(opt,), use_container_width=True)


# ---------------------------------------------------------------- welcome
if ss.chat or ss.get("pending"):
    core.quiet_background()  # once a conversation starts, the background gets out of the way
if not ss.chat:
    hero.render(animated=ss.ribbons)
    st.markdown(f"{conf.branding.tagline} I work out what you mean, ask at most one question, and hold actions for approval.")
    cols = st.columns(2)
    for i, (title, text) in enumerate(EXAMPLES):
        with cols[i % 2].container(border=True, key=f"mbcard-ex{i}"):
            st.markdown(f"**{title}**")
            st.caption(text)
            st.button("Try it", key=f"ex{i}", on_click=queue, args=(text,))

# ---------------------------------------------------------------- history
for i, m in enumerate(ss.chat):
    with st.chat_message(m["role"], avatar=":material/person:" if m["role"] == "user" else ":material/route:"):
        if m["role"] == "user":
            st.markdown(m["content"])
        else:
            render_reply(m, i, last=i == len(ss.chat) - 1)

prompt = st.chat_input("Ask anything. Several requests in one message is fine.", max_chars=conf.limits.max_input_chars)
if prompt:
    queue(prompt)
    core.quiet_background()

# ---------------------------------------------------------------- one turn
text = ss.pop("pending", None)
if text:
    if not ss.get("model"):
        st.warning("Choose a provider, add your key and pick a model in the sidebar first.")
        st.stop()
    if len(text) > conf.limits.max_input_chars:  # chat_input caps typing; this also covers anything else
        st.warning(f"That message is too long. The limit is {conf.limits.max_input_chars:,} characters.")
        st.stop()
    wait = core.rate_check()
    if wait:
        limit, window = core.rate_limit()
        st.warning(f"You've sent {limit} messages in {window // 60} minutes, the demo limit. Try again in {max(1, round(wait / 60))} min.")
        st.stop()
    core.rate_record()
    history = [
        ChatTurn(
            role=m["role"],
            content=m["content"],
            intents=[x["name"] for x in (m.get("meta") or {}).get("intents", [])] if m["role"] == "assistant" else [],
        )
        for m in ss.chat
        if m.get("content")
    ]
    ss.chat.append({"role": "user", "content": text})
    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(text)
    router = ss.get("router_model")
    req = ChatRequest(
        messages=[*history, ChatTurn(role="user", content=text)],
        conversation_id=ss.get("conv_id"),
        provider=ss.provider,
        model=ss.model,
        router_model=None if not router or router == "Same as chat model" else router,
        base_url=ss.get("base_url") or None,
        redact_pii=ss.redact_pii,
        max_tokens=conf.chat.max_tokens_default,
    )
    reply: dict = {"role": "assistant", "content": ""}

    def deltas() -> Iterator[str]:
        for ev, data in service.run_turn(
            c, req, core.user_id(), ss.get(core.KEY_STATE) or None, min(req.max_tokens or 1024, conf.chat.max_tokens_cap), ss.setdefault("prices", {})
        ):
            if ev == "delta":
                yield data["text"]
            elif ev == "meta":
                reply["meta"] = data
                ss.conv_id = data["conversation_id"]
            elif ev == "replace":
                reply["replaced"] = data["reason"]
                reply["replace_text"] = data["text"]
            elif ev in ("clarify", "approval", "usage", "error"):
                reply[ev] = data

    with st.chat_message("assistant", avatar=":material/route:"):
        streamed = st.write_stream(deltas())
    reply["content"] = reply.pop("replace_text", None) or (streamed if isinstance(streamed, str) else "".join(map(str, streamed or [])))
    ss.chat.append(reply)
    st.rerun()
