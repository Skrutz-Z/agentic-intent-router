from __future__ import annotations

import json
from datetime import datetime

import httpx
import numpy as np
import pytest

from app.config import EmbeddingsCfg, load_settings
from app.models import LLMClassification
from app.registry import Registry
from app.understanding import embedder as emb_mod
from app.understanding.classifier import IntentUnderstanding
from app.understanding.embedder import HashingEmbedder, build_embedder
from app.understanding.llm import LLMError, LLMStatus, LLMTimeout, LLMUnavailable, MockLLM, OllamaClient, build_catalog
from app.understanding.segmenter import segment, split_clauses
from app.understanding.semantic import KeywordCues, SemanticMatcher, _near
from app.understanding.slots import (
    extract_attendees,
    extract_duration,
    extract_fields,
    extract_language,
    extract_priority,
    extract_recipient,
    extract_record,
    extract_slots,
    extract_summary_length,
    extract_task_title,
    extract_tone,
    extract_topic,
    extract_translation_text,
    parse_when,
)
from tests.conftest import cls

NOW = datetime(2026, 12, 15, 10, 0)  # Tuesday


@pytest.fixture(scope="module")
def registry() -> Registry:
    s = load_settings()
    return Registry.load(s.path(s.config.app.registry_path))


@pytest.fixture(scope="module")
def matcher(registry: Registry) -> SemanticMatcher:
    return SemanticMatcher(registry, HashingEmbedder(), load_settings().config.routing)


# ---------------- embedder
def test_hashing_embedder_normalized_and_deterministic() -> None:
    e = HashingEmbedder(dim=256)
    a, b = e.encode(["hello world", "hello world"]), e.encode([""])
    assert np.allclose(a[0], a[1]) and abs(np.linalg.norm(a[0]) - 1) < 1e-5
    assert np.linalg.norm(b[0]) == 0


def test_build_embedder_hashing_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    assert isinstance(build_embedder(EmbeddingsCfg(backend="hashing")), HashingEmbedder)

    def boom(*_a: object, **_k: object) -> None:
        raise ImportError("no st")

    monkeypatch.setattr(emb_mod, "SentenceTransformerEmbedder", boom)
    assert isinstance(build_embedder(EmbeddingsCfg(backend="auto")), HashingEmbedder)
    with pytest.raises(ImportError):
        build_embedder(EmbeddingsCfg(backend="sentence-transformers"))


# ---------------- semantic + keywords
@pytest.mark.parametrize(
    "a,b,ok", [("remnd", "remind", True), ("emial", "email", True), ("summrize", "summarize", True), ("cat", "dog", False), ("abc", "abcde", False)]
)
def test_near(a: str, b: str, ok: bool) -> None:
    assert _near(a, b) is ok


def test_keyword_cues(registry: Registry) -> None:
    hits = KeywordCues(registry).hits("pls transl8 this and emial it")
    assert "translate_text" in hits and "draft_email" in hits


@pytest.mark.parametrize(
    "text,intent",
    [
        ("summarize these notes", "summarize_text"),
        ("draft an email to finance", "draft_email"),
        ("remind me to call the bank tomorrow", "create_task"),
        ("status of order 10234", "data_lookup"),
        ("translate this into french", "translate_text"),
        ("i want a refund, this is unacceptable", "complaint_escalation"),
        ("schedule a meeting with sales", "schedule_meeting"),
        ("hello", "general_chat"),
    ],
)
def test_semantic_top(matcher: SemanticMatcher, text: str, intent: str) -> None:
    assert matcher.match(text).top.intent == intent


def test_calibration_monotonic(matcher: SemanticMatcher) -> None:
    assert matcher.calibrate(0.2) < matcher.calibrate(0.4) < matcher.calibrate(0.8)
    r = matcher.match("summarize this")
    assert r.prob_of("summarize_text") == r.top.prob and r.prob_of("nope") == 0.0 and r.margin >= 0


# ---------------- segmenter
def test_segment_newline_payload() -> None:
    s = segment("Summarize this\nLine one of a long pasted document here.\nLine two.")
    assert s.instruction == "Summarize this" and s.payload and s.payload.startswith("Line one")


def test_segment_colon_and_trailing_instruction() -> None:
    s = segment("Summarize this: The vendor agreed to a discount and delivery moves to April. Then email it to Raj.")
    assert s.payload and "vendor" in s.payload and "Raj" not in s.payload
    assert s.clauses == ["Summarize this", "email it to Raj"]


def test_segment_quoted_and_instruction_last() -> None:
    s = segment('Translate "the meeting has been postponed" into German')
    assert s.payload == "the meeting has been postponed" and "this" in s.instruction
    s2 = segment("A very long pasted text block about quarterly results and hiring.\nsummarize the above")
    assert s2.instruction == "summarize the above" and s2.payload


def test_split_clauses() -> None:
    assert split_clauses("look up order 10234 and email the status to the customer") == ["look up order 10234", "email the status to the customer"]
    assert split_clauses("list pros and cons of remote work") == ["list pros and cons of remote work"]
    assert len(split_clauses("check order 55012; then let the customer know")) == 2


# ---------------- slots
@pytest.mark.parametrize(
    "text,expect",
    [
        ("tomorrow at 3pm", (2026, 12, 16, 15, 0)),
        ("next monday", (2026, 12, 21, 9, 0)),
        ("on friday morning", (2026, 12, 18, 9, 0)),
        ("today eod", (2026, 12, 15, 17, 0)),
        ("in 2 days", (2026, 12, 17, 10, 0)),
        ("day after tomorrow at 10:30 am", (2026, 12, 17, 10, 30)),
        ("next week", (2026, 12, 21, 9, 0)),
        ("at noon", (2026, 12, 15, 12, 0)),
        ("at 14:30", (2026, 12, 15, 14, 30)),
        ("this week", (2026, 12, 16, 9, 0)),
        ("in 3 hours", (2026, 12, 15, 13, 0)),
        ("tuesday", (2026, 12, 22, 9, 0)),
    ],
)
def test_parse_when(text: str, expect: tuple[int, ...]) -> None:
    dt, _ = parse_when(text, NOW)  # type: ignore[misc]
    assert (dt.year, dt.month, dt.day, dt.hour, dt.minute) == expect


def test_parse_when_none_and_monitor_not_monday() -> None:
    assert parse_when("monitor the dashboard", NOW) is None
    dt, _ = parse_when("tonight", NOW)  # type: ignore[misc]
    assert dt.hour == 18


def test_slot_extractors() -> None:
    assert extract_recipient("draft an email to my manager asking for friday off") == "my manager"
    assert extract_recipient("email it to raj") == "raj"
    assert extract_recipient("send to <EMAIL_ADDRESS>") == "<EMAIL_ADDRESS>"
    assert extract_recipient("translate this to spanish") is None
    assert extract_topic("write to finance about the Q3 invoice.") == "the Q3 invoice"
    assert extract_topic("email ann about the invoice, she can call me") == "the invoice"
    assert extract_task_title("remind me 2 renew the licence tmrw") == "renew the licence"
    assert extract_tone("a formal note") == "formal" and extract_tone("hi") is None
    assert extract_task_title("remind me to call the supplier tomorrow") == "call the supplier"
    assert extract_task_title("please add 'order badges' to my tasks") == "order badges"
    assert extract_task_title("add todo: fix the link") == "fix the link"
    assert extract_priority("urgent please") == "high" and extract_priority("no rush") == "low" and extract_priority("x") is None
    assert extract_record("check ticket TCK-881") == ("TCK-881", "ticket")
    assert extract_record("is ticket 4410 done") == ("TCK-4410", "ticket")
    assert extract_record("stock for wid-200") == ("WID-200", "inventory")
    assert extract_record("order #55012") == ("55012", "order")
    assert extract_record("nothing here") is None
    assert extract_language("translate to german") == "German" and extract_language("hello") is None
    assert extract_translation_text("how do you say good luck in spanish") == "good luck"
    assert extract_attendees("schedule a meeting with priya tomorrow at 3pm") == "priya"
    assert extract_attendees("organize a standup") == "the team"
    assert extract_attendees("move my 2pm meeting") == "existing attendees"
    assert (
        extract_duration("a 45 minute call") == "45 minutes"
        and extract_duration("an hour") == "1 hour"
        and extract_duration("quick sync") == "15 minutes"
    )
    assert extract_summary_length("tl;dr") == "1 sentence" and extract_summary_length("3 bullets") == "3 bullet points"
    assert "amounts" in (extract_fields("find the dollar amounts") or "")


def test_extract_slots_per_intent(registry: Registry) -> None:
    s = extract_slots(registry.get("schedule_meeting"), "schedule a 30 min sync with marketing next tuesday about pricing", None, "", NOW)
    assert s["attendees"] == "marketing" and s["duration"] == "30 minutes" and "Dec" in s["when"] and s["topic"] == "pricing"
    s = extract_slots(registry.get("data_lookup"), "where is order 77821", None, "", NOW)
    assert s == {"record_id": "77821", "record_type": "order"}
    s = extract_slots(registry.get("summarize_text"), "summarize", "long pasted text here", "", NOW)
    assert s["text"] == "long pasted text here"


# ---------------- LLM client (httpx MockTransport; no network)
def _transport(handler):
    return httpx.MockTransport(handler)


def test_ollama_health_states() -> None:
    ok = OllamaClient("http://x", "m:1", transport=_transport(lambda r: httpx.Response(200, json={"models": [{"name": "m:1"}]})))
    assert ok.health()[0]
    missing = OllamaClient("http://x", "m:1", transport=_transport(lambda r: httpx.Response(200, json={"models": []})))
    assert not missing.health()[0] and "ollama pull" in missing.health()[1]

    def down(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    assert not OllamaClient("http://x", "m", transport=_transport(down)).health()[0]


def test_ollama_classify_and_generate() -> None:
    payload = {
        "intents": [{"name": "summarize_text", "confidence": 0.9, "slots": {"length": "short", "x": None}}],
        "confidence": 0.88,
        "reasoning_summary": "r",
        "risk_level": "low",
    }
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        seen.update(body)
        content = json.dumps(payload) if "format" in body else "hello"
        return httpx.Response(200, json={"message": {"content": content}})

    c = OllamaClient("http://x", "m", classify_max_tokens=50, transport=_transport(handler))
    out = c.classify("summarize this", "pasted", [])
    assert out.intents[0].name == "summarize_text" and out.intents[0].slots == {"length": "short"}
    assert seen["options"]["num_predict"] == 50 and seen["stream"] is False and "<<<" in seen["messages"][1]["content"]
    assert c.generate("sys", "user") == "hello"


def test_ollama_errors() -> None:
    def timeout(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    def refused(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no")

    with pytest.raises(LLMTimeout):
        OllamaClient("http://x", "m", transport=_transport(timeout)).generate("s", "u")
    with pytest.raises(LLMUnavailable):
        OllamaClient("http://x", "m", transport=_transport(refused)).generate("s", "u")
    with pytest.raises(LLMError):
        OllamaClient("http://x", "m", transport=_transport(lambda r: httpx.Response(500))).generate("s", "u")
    bad = OllamaClient("http://x", "m", transport=_transport(lambda r: httpx.Response(200, json={"message": {"content": "not json"}})))
    with pytest.raises(LLMError):
        bad.classify("x", None, [])
    wrapped = OllamaClient(
        "http://x",
        "m",
        transport=_transport(
            lambda r: httpx.Response(
                200, json={"message": {"content": 'Sure! {"intents":[{"name":"general_chat","confidence":0.7}],"confidence":0.7}'}}
            )
        ),
    )
    assert wrapped.classify("hi", None, []).intents[0].name == "general_chat"
    invalid = OllamaClient("http://x", "m", transport=_transport(lambda r: httpx.Response(200, json={"message": {"content": '{"intents": []}'}})))
    with pytest.raises(LLMError):
        invalid.classify("x", None, [])


def test_catalog_and_status(registry: Registry) -> None:
    cat = build_catalog(registry.all())
    assert "summarize_text" in cat and "text*" in cat
    st = LLMStatus(MockLLM(available=True), interval_s=0.01)
    assert st.refresh() and st.online
    st.mark_offline("x")
    assert not st.online
    st.start()
    st.stop()
    assert not LLMStatus(None).refresh()


def test_mock_llm() -> None:
    m = MockLLM()
    with pytest.raises(LLMError):
        m.classify("x", None, [])
    assert m.generate("s", "u").startswith("[mock answer]")
    m2 = MockLLM(raise_on_call=LLMTimeout)
    with pytest.raises(LLMTimeout):
        m2.generate("s", "u")


# ---------------- classifier
def _und(registry: Registry, matcher: SemanticMatcher, llm: MockLLM | None) -> IntentUnderstanding:
    st = LLMStatus(llm)
    st.refresh()
    return IntentUnderstanding(registry, matcher, llm, st, load_settings().config.routing)


def test_confident_semantic_skips_llm(registry: Registry, matcher: SemanticMatcher) -> None:
    llm = MockLLM(classification=cls(("general_chat", 0.9)))
    u = _und(registry, matcher, llm).understand(segment("remind me to call the supplier tomorrow"))
    assert not u.used_llm and u.predictions[0].name == "create_task" and llm.calls == []


def test_unsure_uses_llm_and_combines(registry: Registry, matcher: SemanticMatcher) -> None:
    llm = MockLLM(classification=cls(("answer_question", 0.95, {"question": "q"}), confidence=0.95))
    u = _und(registry, matcher, llm).understand(segment("could you clarify the overtime thing"))
    assert u.used_llm and u.predictions[0].name == "answer_question" and u.predictions[0].source == "combined"
    assert u.llm_slots["answer_question"] == {"question": "q"}


def test_llm_multi_intent_and_unknown_names(registry: Registry, matcher: SemanticMatcher) -> None:
    llm = MockLLM(classification=cls(("translate_text", 0.9), ("bogus_intent", 0.9), ("draft_email", 0.8)))
    u = _und(registry, matcher, llm).understand(segment("render it in french plus mail it over to Klaus"))
    assert [p.name for p in u.predictions] == ["translate_text", "draft_email"]


def test_llm_failures_fall_back(registry: Registry, matcher: SemanticMatcher) -> None:
    for exc, marker in [(LLMTimeout, "timeout"), (LLMUnavailable, "unavailable"), (LLMError, "invalid")]:
        llm = MockLLM(raise_on_call=exc)
        und = _und(registry, matcher, llm)
        u = und.understand(segment("could you clarify the overtime thing"))
        assert not u.used_llm and u.llm_error and u.llm_error.startswith(marker)
        if exc is LLMUnavailable:
            assert not und.status.online


def test_low_confidence_routes_to_fallback(registry: Registry, matcher: SemanticMatcher) -> None:
    u = _und(registry, matcher, None).understand(segment("zxqv plorp"))
    assert u.predictions[0].name == "general_fallback" and u.predictions[0].source == "fallback"


def test_llm_says_fallback(registry: Registry, matcher: SemanticMatcher) -> None:
    llm = MockLLM(classification=LLMClassification.model_validate({"intents": [{"name": "general_fallback", "confidence": 0.9}], "confidence": 0.9}))
    und = _und(registry, matcher, llm)
    und.cfg = und.cfg.model_copy(update={"llm_skip_confidence": 1.0})  # force the LLM path
    u = und.understand(segment("what's the capital of peru"))
    assert u.predictions[0].name == "general_fallback" and u.confidence >= 0.3
