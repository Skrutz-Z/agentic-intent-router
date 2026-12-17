from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.container import Container
from app.main import create_app
from tests.conftest import R, U


def test_spa_pages_served_from_build(offline: Container, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.main as main

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>Momentuum blue</title>", encoding="utf-8")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "theme-init.js").write_text("//", encoding="utf-8")
    monkeypatch.setattr(main, "WEB_DIST", tmp_path)
    with TestClient(create_app(offline, start_health_thread=False)) as c:
        assert "Momentuum blue" in c.get("/").text and "Momentuum blue" in c.get("/review").text
        assert c.get("/assets/app.js").status_code == 200
        assert c.get("/favicon.svg").headers["content-type"].startswith("image/svg")
        assert c.get("/theme-init.js").status_code == 200
        assert c.get("/docs").status_code == 200


def test_unbuilt_frontend_explains_itself(offline: Container, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.main as main

    monkeypatch.setattr(main, "WEB_DIST", tmp_path / "missing")
    with TestClient(create_app(offline, start_health_thread=False)) as c:
        r = c.get("/")
        assert r.status_code == 503 and "npm run build" in r.text
        assert c.get("/favicon.svg").status_code == 404 and c.get("/theme-init.js").status_code == 404


def test_me_reports_role(client: TestClient) -> None:
    assert client.get("/api/me", headers=U).json()["role"] == "user"
    assert client.get("/api/me", headers=R).json()["role"] == "reviewer"


def test_security_headers(client: TestClient) -> None:
    h = client.get("/").headers
    assert "default-src 'self'" in h["content-security-policy"] and h["x-frame-options"] == "DENY"
    assert h["x-content-type-options"] == "nosniff" and h["referrer-policy"] == "no-referrer"
    assert "cdn.jsdelivr.net" in client.get("/docs").headers["content-security-policy"]


def test_cors_localhost_only(client: TestClient) -> None:
    ok = client.options("/api/route", headers={"Origin": "http://localhost:8000", "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:8000"
    bad = client.options("/api/route", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers


def test_status_public(client: TestClient) -> None:
    s = client.get("/api/status").json()
    assert s["llm_online"] is False and s["policy_placeholders"] and s["auth_configured"] is True


def test_auth_and_roles(client: TestClient) -> None:
    assert client.post("/api/route", json={"text": "hi"}).status_code == 401
    assert client.post("/api/route", json={"text": "hi"}, headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/reviews", headers=U).status_code == 403
    assert client.get("/api/reviews", headers=R).status_code == 200
    assert client.post("/api/route", json={"text": "hi"}, headers=R).status_code == 200  # reviewers can use intake


def test_route_and_poll(client: TestClient) -> None:
    r = client.post("/api/route", json={"text": "remind me to call the supplier tomorrow"}, headers=U).json()
    assert r["status"] == "needs_approval" and r["review_id"]
    assert client.get(f"/api/requests/{r['request_id']}", headers=U).json()["status"] == "needs_approval"
    assert client.get("/api/requests/nope", headers=U).status_code == 404
    rv = client.get(f"/api/reviews/{r['review_id']}", headers=R).json()
    assert rv["reasons"] == ["side_effects"]
    d = client.post(f"/api/reviews/{r['review_id']}/decision", json={"action": "approve"}, headers=R)
    assert d.status_code == 200
    assert client.get(f"/api/requests/{r['request_id']}", headers=U).json()["status"] == "answered"
    assert client.post(f"/api/reviews/{r['review_id']}/decision", json={"action": "approve"}, headers=R).status_code == 400
    f = client.post(f"/api/reviews/{r['review_id']}/feedback", json={"label": "up"}, headers=R)
    assert f.status_code == 200
    assert client.post(f"/api/reviews/{r['review_id']}/feedback", json={"label": "down", "corrected_intent": "zzz"}, headers=R).status_code == 400
    assert client.get("/api/reviews/9999", headers=R).status_code == 404
    assert client.get("/api/reviews?status=all", headers=R).json()


def test_reviewer_endpoints(client: TestClient) -> None:
    client.post("/api/route", json={"text": "hello"}, headers=U)
    assert client.get("/api/metrics", headers=R).json()["requests_total"] >= 1
    assert client.get("/api/audit/verify", headers=R).json()["ok"] is True
    assert len(client.get("/api/policies", headers=R).json()) == 3
    assert any(i["name"] == "general_fallback" for i in client.get("/api/intents", headers=U).json())


def test_input_limits(client: TestClient, offline: Container) -> None:
    too_long = "a" * (offline.settings.config.limits.max_input_chars + 5)
    assert client.post("/api/route", json={"text": too_long}, headers=U).status_code == 413
    huge = "a" * (offline.settings.config.limits.max_body_bytes + 10)
    assert client.post("/api/route", json={"text": huge}, headers=U).status_code == 413
    assert client.post("/api/route", json={"text": "  \u200b "}, headers=U).status_code == 422
    assert client.post("/api/route", json={"text": "hi", "conversation_id": "bad id!"}, headers=U).status_code == 422


def test_chunked_body_limit(client: TestClient, offline: Container) -> None:
    big = b'{"text": "' + b"a" * (offline.settings.config.limits.max_body_bytes + 10) + b'"}'

    def gen():
        yield big

    r = client.post("/api/route", content=gen(), headers={**U, "Content-Type": "application/json"})
    assert r.status_code == 413


def test_rate_limit(offline: Container) -> None:
    offline.settings.config.limits.rate_limit_per_minute = 2
    with TestClient(create_app(offline, start_health_thread=False)) as tc:
        codes = [tc.post("/api/route", json={"text": "hi"}, headers=U).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
