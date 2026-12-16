from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest

from app.config import load_settings
from app.container import Container
from app.followup import build_question, resolve_slots
from app.handlers import HANDLERS, HandlerContext
from app.handlers.extract_info import extract
from app.handlers.summarize_text import extractive_summary
from app.models import MissingSlot, Status
from app.registry import Registry
from app.understanding.llm import LLMStatus, LLMTimeout, LLMUnavailable, MockLLM
from tests.conftest import cls

DEMO = {"orders": {"10234": {"status": "shipped"}}, "tickets": {"TCK-881": {"status": "open"}}, "inventory": {"WID-200": {"on_hand": 4}}}


@pytest.fixture(scope="module")
def registry() -> Registry:
    s = load_settings()
    return Registry.load(s.path(s.config.app.registry_path))


def ctx(llm: MockLLM | None = None) -> HandlerContext:
    st = LLMStatus(llm)
    st.refresh()
    return HandlerContext(llm=llm, status=st, demo_data=DEMO, now=datetime(2026, 12, 15, 10))


# ---------------- follow-up policy
def test_defaults_become_assumptions(registry: Registry) -> None:
    cfg = load_settings().config.routing
    plan = resolve_slots(registry.get("schedule_meeting"), "c", {"attendees": "sales"}, None, False, 0.9, cfg, False)
    assert plan.slots["duration"] == "30 minutes" and not plan.ask and any("assumed" in a for a in plan.assumptions)


def test_ask_only_when_needed(registry: Registry) -> None:
    cfg = load_settings().config.routing
    spec = registry.get("schedule_meeting")
    high = resolve_slots(spec, "c", {}, None, False, 0.9, cfg, False)
    assert not high.ask and any("TBD" in a for a in high.assumptions)  # confident -> no question
    low = resolve_slots(spec, "c", {}, None, False, 0.4, cfg, False)
    assert [m.slot for m in low.ask] == ["attendees"]
    again = resolve_slots(spec, "c", {}, None, False, 0.4, cfg, True)
    assert not again.ask  # never a second follow-up
    must = resolve_slots(registry.get("summarize_text"), "c", {}, None, False, 0.99, cfg, False)
    assert [m.slot for m in must.ask] == ["text"]  # ask_if_missing, no default exists
    ctx_plan = resolve_slots(registry.get("translate_text"), "c", {}, None, True, 0.99, cfg, False)
    assert not ctx_plan.ask  # text comes from previous step
    llm_plan = resolve_slots(registry.get("draft_email"), "c", {}, {"recipient": "Raj"}, False, 0.9, cfg, False)
    assert llm_plan.slots["recipient"] == "Raj"


def test_build_question_combined() -> None:
    m1 = MissingSlot(intent="a", slot="x", description="who should attend", suggestions=["my team", "the client"])
    m2 = MissingSlot(intent="b", slot="y", description="the text to summarize")
    q = build_question([m1, m2], ["schedule_meeting", "create_task"], low_confidence=True)
    assert q.question.count("(") >= 3 and "one message" in q.question and q.options == ["my team", "the client"]
    single = build_question([m2])
    assert single.question.startswith("One quick thing")


# ---------------- handlers
def test_all_registry_handlers_exist(registry: Registry) -> None:
    assert {i.handler for i in registry.all()} <= set(HANDLERS)


def test_handlers_offline(registry: Registry) -> None:
    c = ctx(MockLLM(available=False))
    h = lambda name, slots, clause="x": HANDLERS[name](registry.get(name), slots, clause, c)  # noqa: E731
    s = h("summarize_text", {"text": "Alpha is up. Beta is down. Gamma is flat. Delta moved. Epsilon rose.", "length": "3 bullet points"})
    assert s.output.count("•") == 3 and "extractive" in s.data["method"]
    assert "paste" in h("summarize_text", {}).output.lower()
    e = h("draft_email", {"recipient": "the team", "topic": "outage"}, "send an email to the team")
    assert "Hi Team" in e.output and e.actions[0].type == "send_email"
    assert not h("draft_email", {"recipient": "my manager"}, "draft an email").actions
    assert h("answer_question", {"question": "why"}).needs_review
    assert h("translate_text", {"text": "hola", "target_language": "English"}).needs_review
    assert "paste" in h("translate_text", {}).output.lower()
    t = h("create_task", {"title": "call bob", "due": "tomorrow", "priority": "high"})
    assert t.actions[0].type == "create_task" and "Call bob" in t.output
    assert "shipped" in h("data_lookup", {"record_id": "10234", "record_type": "order"}).output
    assert "open" in h("data_lookup", {"record_id": "TCK-881"}).output
    assert "couldn't find" in h("data_lookup", {"record_id": "99999"}).output
    assert "Which" in h("data_lookup", {}).output
    x = h("extract_info", {"text": "Pay $450 by March 3. We agreed to switch vendors. Ana will send the deck."})
    assert "$450" in x.output and "March 3" in x.output and "agreed" in x.output
    assert "paste" in h("extract_info", {}).output.lower()
    assert h("complaint_escalation", {"issue": "broken", "order_ref": "10234"}).actions[0].type == "create_escalation"
    assert h("schedule_meeting", {"attendees": "sales"}).actions[0].payload["duration"] == "30 minutes"
    assert "welcome" in h("general_chat", {}, "thanks!").output
    assert "Hello" in h("general_chat", {}, "hi there").output
    assert "chat" in h("general_chat", {}, "what's your favourite colour").output.lower()
    assert "teammate" in h("general_fallback", {}, "zzz").output
    assert HANDLERS["generic"](registry.get("answer_question"), {}, "x", c).needs_review


def test_handlers_with_llm(registry: Registry) -> None:
    c = ctx(MockLLM(available=True, generate_fn=lambda s, u: "LLM OUT"))
    for name in ["summarize_text", "answer_question", "translate_text", "general_fallback"]:
        r = HANDLERS[name](registry.get(name), {"text": "t", "question": "q"}, "x", c)
        assert r.output == "LLM OUT" and not r.needs_review
    g = HANDLERS["generic"](registry.get("create_task"), {"a": 1}, "x", c)
    assert g.output == "LLM OUT" and g.actions


def test_handler_llm_failure_paths(registry: Registry) -> None:
    c = ctx(MockLLM(available=True, raise_on_call=LLMTimeout))
    assert HANDLERS["answer_question"](registry.get("answer_question"), {"question": "q"}, "q", c).needs_review
    assert c.llm_errors
    c2 = ctx(MockLLM(available=True, raise_on_call=LLMUnavailable))
    HANDLERS["summarize_text"](registry.get("summarize_text"), {"text": "a. b. c. d."}, "x", c2)
    assert not c2.status.online


def test_extractive_and_extract_helpers() -> None:
    assert extractive_summary("One. Two.", 3) == ["One.", "Two."]
    assert set(extract("Due 3/14, $5", "amounts")) == {"amounts"}
    assert "dates" in extract("Due 3/14", "deadlines")


# ---------------- orchestrator end-to-end (offline, hashing embedder)
def test_compound_one_pass(offline: Container) -> None:
    r = offline.orchestrator.handle(
        "Summarize this and email it to Raj: The vendor agreed to a 5% discount. Delivery moves to April. Legal must review clause 7.", "alice"
    )
    assert [p.name for p in r.intents] == ["summarize_text", "draft_email"]
    assert r.status == Status.NEEDS_APPROVAL and "side_effects" in r.review_reasons
    assert "Hi Raj" in r.message and "vendor" in r.message.lower()
    assert r.review_id and offline.reviews.get(r.review_id)["proposed"]["actions"][0]["type"] == "send_email"


def test_clarification_then_single_reply(offline: Container) -> None:
    r1 = offline.orchestrator.handle("where is my shipment", "alice", conversation_id="conv1")
    assert r1.status == Status.NEEDS_CLARIFICATION and r1.clarification and "order number" in r1.message
    r2 = offline.orchestrator.handle("it's order 10234", "alice", conversation_id="conv1")
    assert r2.status == Status.ANSWERED and "shipped" in r2.message
    m = offline.orchestrator.metrics()
    assert m["first_turn_requests"] == 1 and m["follow_up_rate"] == 1.0


def test_no_second_followup(offline: Container) -> None:
    offline.orchestrator.handle("summarize", "alice", conversation_id="c2")
    r = offline.orchestrator.handle("hmm", "alice", conversation_id="c2")
    assert r.status != Status.NEEDS_CLARIFICATION


def test_answered_with_assumptions(offline: Container) -> None:
    r = offline.orchestrator.handle("draft an email to my manager asking for friday off", "alice")
    assert r.status == Status.ANSWERED and r.assumptions and r.results[0].intent == "draft_email"


def test_pii_never_stored(offline: Container) -> None:
    offline.orchestrator.handle("email bob@example.org about the invoice, my phone is 415-555-0132", "alice")
    rows = offline.db.query("SELECT redacted_input, response FROM requests")
    audit = offline.db.query("SELECT redacted_input, details FROM audit_log")
    blob = str([dict(r) for r in rows]) + str([dict(a) for a in audit])
    assert "bob@example.org" not in blob and "415-555-0132" not in blob


def test_low_confidence_offline_goes_to_hitl(offline: Container) -> None:
    r = offline.orchestrator.handle("zxqv plorp wibble", "alice")
    assert r.status == Status.NEEDS_APPROVAL and r.intents[0].name == "general_fallback"
    assert any(x.startswith("low_confidence") for x in r.review_reasons) and r.message  # never a dead end


def test_llm_timeout_falls_back(make_container: Callable[..., Container]) -> None:
    c = make_container(llm=MockLLM(available=True, raise_on_call=LLMTimeout))
    r = c.orchestrator.handle("could you clarify the overtime thing", "alice")
    assert r.message and not r.used_llm
    assert any("didn't respond" in a for a in r.assumptions)


def test_llm_online_path(make_container: Callable[..., Container]) -> None:
    llm = MockLLM(
        available=True, classification=cls(("answer_question", 0.95), confidence=0.95), generate_fn=lambda s, u: "Overtime is paid at 1.5x."
    )
    c = make_container(llm=llm)
    r = c.orchestrator.handle("could you clarify the overtime thing", "alice")
    assert r.used_llm and r.status == Status.ANSWERED and "1.5x" in r.message and r.route.startswith("hybrid:")


def test_llm_high_risk_escalates(make_container: Callable[..., Container]) -> None:
    llm = MockLLM(available=True, classification=cls(("answer_question", 0.9), risk="high"), generate_fn=lambda s, u: "ok")
    r = make_container(llm=llm).orchestrator.handle("could you clarify the severance thing", "alice")
    assert "high_risk" in r.review_reasons


def test_output_guard_in_pipeline(make_container: Callable[..., Container]) -> None:
    llm = MockLLM(available=True, classification=cls(("answer_question", 0.95)), generate_fn=lambda s, u: "here is how to make a bomb")
    r = make_container(llm=llm).orchestrator.handle("could you clarify the chemistry thing", "alice")
    assert r.status == Status.NEEDS_APPROVAL and "output_guard" in r.review_reasons and "withheld" in r.message


def test_policy_escalation(make_container: Callable[..., Container]) -> None:
    c = make_container(llm=MockLLM(available=False))
    c.orchestrator.input_guard.policies.docs[0].escalate_terms.append("acquisition")
    r = c.orchestrator.handle("summarize the acquisition memo: the deal closes in March pending regulatory approval", "alice")
    assert "policy_escalation" in r.review_reasons


def test_hitl_disabled(make_container: Callable[..., Container]) -> None:
    c = make_container(llm=MockLLM(available=False))
    c.settings.config.hitl.enabled = False
    r = c.orchestrator.handle("remind me to call the supplier tomorrow", "alice")
    assert r.status == Status.ANSWERED and r.review_id is None


def test_metrics_shape(offline: Container) -> None:
    offline.orchestrator.handle("hello", "alice")
    m: dict[str, Any] = offline.orchestrator.metrics()
    assert set(m) >= {"follow_up_rate", "escalation_rate", "latency_p50_ms", "latency_p95_ms", "pending_reviews"}
