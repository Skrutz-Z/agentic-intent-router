import io
import json

import pytest

from intent_router.classifier import OUT_OF_SCOPE, OllamaClassifier
from intent_router.config import load_intents
from intent_router.router import decide_route


def test_decide_route():
    assert decide_route([("a", 0.6), ("b", 0.2), (OUT_OF_SCOPE, 0.1)], 0.35, 0.1, 0.25) == (
        "accept",
        ["a"],
    )
    assert decide_route([("a", 0.4), ("b", 0.35), (OUT_OF_SCOPE, 0.1)], 0.35, 0.1, 0.25) == (
        "clarify",
        ["a", "b"],
    )
    assert decide_route([(OUT_OF_SCOPE, 0.7), ("a", 0.2), ("b", 0.1)], 0.35, 0.1, 0.25) == (
        "reject",
        [],
    )
    assert decide_route([("a", 0.2), ("b", 0.15), (OUT_OF_SCOPE, 0.1)], 0.35, 0.1, 0.25) == (
        "reject",
        [],
    )


def test_ollama_classifier_parses_response(monkeypatch):
    intents, _ = load_intents()
    clf = OllamaClassifier(intents)
    sent = {}

    def fake_urlopen(req, timeout):
        sent["body"] = json.loads(req.data)
        return io.BytesIO(json.dumps({"response": '{"intent": "book_room"}'}).encode())

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    ranked = clf.rank("I need a room tomorrow")
    assert ranked[0] == ("book_room", 0.9)
    assert abs(sum(p for _, p in ranked) - 1) < 1e-9
    assert "book_room" in sent["body"]["prompt"] and sent["body"]["options"]["temperature"] == 0


def test_ollama_classifier_handles_garbage(monkeypatch):
    intents, _ = load_intents()
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda req, timeout: io.BytesIO(b'{"response": "not json"}')
    )
    assert OllamaClassifier(intents).rank("hello")[0][0] == OUT_OF_SCOPE


def test_http_api(router):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from intent_router.api import create_app

    client = TestClient(create_app(router))
    r = client.post("/messages", json={"user": "me@acme.com", "text": "install photoshop"}).json()
    assert r["status"] == "pending_approval"
    pending = client.get("/approvals").json()
    assert [a["id"] for a in pending] == [r["approval_id"]]
    own = client.post(
        f"/approvals/{r['approval_id']}/decision", json={"approver": "me@acme.com", "approve": True}
    )
    assert own.status_code == 403
    ok = client.post(
        f"/approvals/{r['approval_id']}/decision",
        json={"approver": "boss@acme.com", "approve": True},
    ).json()
    assert ok["status"] == "completed"
    assert client.get("/audit/verify").json()["intact"] is True
    assert (
        client.post("/approvals/999/decision", json={"approver": "x", "approve": True}).status_code
        == 404
    )
