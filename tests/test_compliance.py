"""Audit chain, HITL queue, retention purge, policies, config, registry and scripts."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
import yaml

from app.audit import GENESIS, AuditLog
from app.config import ROOT, Config, _parse_keys, load_settings
from app.container import Container
from app.hitl import ReviewError, ReviewQueue
from app.models import Status
from app.policies import load_policies
from app.registry import Registry
from app.storage import Database
from scripts import export_labels, purge, verify_audit


@pytest.fixture
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "a.db")


# ---------------- audit chain
def test_chain_verifies_and_detects_tampering(db: Database) -> None:
    log = AuditLog(db)
    for i in range(5):
        log.append("request", request_id=f"r{i}", redacted_input=f"text {i}", intents=["x"], confidence=0.5)
    assert log.verify().ok and log.verify().rows == 5
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        db.execute("UPDATE audit_log SET redacted_input = 'evil' WHERE id = 2")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        db.execute("DELETE FROM audit_log WHERE id = 2")
    # attacker with raw DB access drops the trigger and edits a row -> detected
    db.execute("DROP TRIGGER audit_no_update")
    db.execute("UPDATE audit_log SET redacted_input = 'evil' WHERE id = 3")
    r = log.verify()
    assert not r.ok and r.first_bad_id == 3 and "modified" in r.message


def test_chain_detects_deletion(db: Database) -> None:
    log = AuditLog(db)
    for i in range(4):
        log.append("e", request_id=str(i))
    db.execute("DROP TRIGGER audit_no_delete")
    db.execute("DELETE FROM audit_log WHERE id = 2")
    r = log.verify()
    assert not r.ok and r.first_bad_id == 3


def test_purge_keeps_chain_valid(db: Database) -> None:
    log = AuditLog(db)
    for i in range(3):
        log.append("old", request_id=str(i))
    db.execute(
        "INSERT INTO requests (id, ts, conversation_id, user_id, redacted_input, status, intents, confidence, route, response) VALUES ('x', '2000-01-01', 'c', 'u', 't', 'answered', '[]', 0, 'r', '{}')"
    )
    # back-date the first two audit rows' ts is impossible (append-only), so purge with a future cutoff via days=0 semantics:
    counts = purge.purge(db, days=1, dry_run=True)
    assert counts["requests"] == 1 and counts["audit_log"] == 0
    db.conn.execute("UPDATE audit_maintenance SET allow_delete = 0")
    counts = purge.purge(db, days=1)
    assert counts["requests"] == 1
    assert db.query("SELECT COUNT(*) AS n FROM requests")[0]["n"] == 0
    assert log.verify().ok


def test_purge_moves_anchor(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    log = AuditLog(db)
    monkeypatch.setattr("app.audit.utcnow", lambda: "2000-01-01T00:00:00.000000+00:00")
    log.append("old1")
    log.append("old2")
    monkeypatch.undo()
    log.append("new1")
    counts = purge.purge(db, days=30)
    assert counts["audit_log"] == 2
    anchor = db.query("SELECT anchor_hash FROM audit_anchor")[0]["anchor_hash"]
    assert anchor != GENESIS
    r = log.verify()
    assert r.ok and r.rows == 2  # new1 + retention_purge event
    assert db.query("SELECT allow_delete FROM audit_maintenance")[0]["allow_delete"] == 0


# ---------------- HITL
def _queue(db: Database) -> ReviewQueue:
    return ReviewQueue(db, AuditLog(db), ["create_task", "draft_email"])


def test_approve_executes_mock_actions(db: Database) -> None:
    q = _queue(db)
    rid = q.enqueue(
        "req1",
        ["side_effects"],
        {"message": "Task ready", "actions": [{"type": "create_task", "payload": {"title": "x"}}], "intents": ["create_task"]},
    )
    assert q.list()[0]["id"] == rid
    out = q.decide(rid, "rita", "approve")
    assert out["status"] == "approved" and "executed" in out["final_response"]
    assert db.query("SELECT action_type FROM outbox")[0]["action_type"] == "create_task"
    with pytest.raises(ReviewError, match="already"):
        q.decide(rid, "rita", "approve")
    assert q.list("approved")[0]["reviewer_id"] == "rita" and q.list(None)


def test_edit_reject_and_errors(db: Database) -> None:
    q = _queue(db)
    a = q.enqueue("r1", ["x"], {"message": "m"})
    b = q.enqueue("r2", ["x"], {"message": "m"})
    with pytest.raises(ReviewError):
        q.decide(a, "rita", "edit")
    assert q.decide(a, "rita", "edit", edited_response="better")["final_response"] == "better"
    with pytest.raises(ReviewError, match="reason"):
        q.decide(b, "rita", "reject")
    assert q.decide(b, "rita", "reject", reason="policy")["status"] == "rejected"
    with pytest.raises(ReviewError):
        q.get(999)
    c = q.enqueue("r3", [], {})
    with pytest.raises(ReviewError):
        q.decide(c, "rita", "explode")


def test_feedback_saves_labelled_data(db: Database) -> None:
    q = _queue(db)
    rid = q.enqueue("r1", ["x"], {"intents": ["draft_email"], "redacted_input": "remind me to pay rent"})
    q.feedback(rid, "rita", "down", "create_task")
    q.feedback(rid, "rita", "up")
    rows = db.query("SELECT intent, label FROM labelled_examples ORDER BY id")
    assert [(r["intent"], r["label"]) for r in rows] == [("create_task", "corrected"), ("draft_email", "confirmed")]
    with pytest.raises(ReviewError):
        q.feedback(rid, "rita", "down", "not_an_intent")


def test_decision_updates_request(offline: Container) -> None:
    r = offline.orchestrator.handle("remind me to call the supplier tomorrow", "alice")
    assert r.review_id
    offline.reviews.decide(r.review_id, "rita", "approve")
    row = offline.db.query("SELECT status, response FROM requests WHERE id = ?", (r.request_id,))[0]
    assert row["status"] == Status.ANSWERED.value and '"initial_status": "needs_approval"' in row["response"]
    assert offline.audit.verify().ok


# ---------------- config / registry / policies
def test_parse_keys_ignores_placeholders() -> None:
    assert _parse_keys("a:REPLACE_WITH_RANDOM_KEY,b:short,c:" + "k" * 20 + ",junk") == {"k" * 20: "c"}


def test_threshold_ordering_validated() -> None:
    with pytest.raises(ValueError):
        Config.model_validate({"routing": {"escalation_threshold": 0.9, "clarify_threshold": 0.5}})


def test_load_settings_from_files(tmp_path: Path) -> None:
    (tmp_path / "c.yaml").write_text("limits: {max_input_chars: 100}\n", encoding="utf-8")
    (tmp_path / ".env").write_text("USER_API_KEYS=bob:" + "x" * 24 + "\nOLLAMA_MODEL=phi4-mini\n", encoding="utf-8")
    s = load_settings(tmp_path / "c.yaml", tmp_path / ".env")
    assert s.config.limits.max_input_chars == 100 and s.user_keys == {"x" * 24: "bob"} and s.ollama_model == "phi4-mini"
    assert s.path("/abs").is_absolute() and str(s.path("rel")).startswith(str(ROOT))


def _write_registry(tmp_path: Path, intents: list[dict]) -> Path:
    p = tmp_path / "r.yaml"
    p.write_text(yaml.safe_dump({"intents": intents}), encoding="utf-8")
    return p


def test_registry_validation(tmp_path: Path) -> None:
    fb = {"name": "general_fallback", "description": "d", "fallback": True, "handler": "general_fallback"}
    ok = {"name": "a", "description": "d", "examples": ["x"], "handler": "generic"}
    r = Registry.load(_write_registry(tmp_path, [ok, fb]), known_handlers={"generic", "general_fallback"})
    assert r.names == ["a", "general_fallback"] and "a" in r and r.fallback == "general_fallback" and len(r.routable()) == 1
    for bad in ([ok, ok, fb], [ok], [{**ok, "examples": []}, fb]):
        with pytest.raises(ValueError):
            Registry.load(_write_registry(tmp_path, bad))
    with pytest.raises(ValueError, match="unknown handler"):
        Registry.load(_write_registry(tmp_path, [{**ok, "handler": "nope"}, fb]), known_handlers={"generic", "general_fallback"})


def test_new_intent_via_yaml_only(tmp_path: Path) -> None:
    s = load_settings()
    data = yaml.safe_load(Path(s.path(s.config.app.registry_path)).read_text(encoding="utf-8"))
    data["intents"].insert(
        0,
        {
            "name": "book_room",
            "description": "Reserve a conference room",
            "handler": "generic",
            "side_effects": True,
            "examples": ["book a conference room", "reserve meeting room 4b"],
            "keywords": ["conference room", "meeting room"],
        },
    )
    p = tmp_path / "intents.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    from app.container import build_container
    from app.understanding.embedder import HashingEmbedder

    s.config.app.registry_path = str(p)
    cont = build_container(s, llm=None, embedder=HashingEmbedder(), db_path=str(tmp_path / "x.db"))
    r = cont.orchestrator.handle("please reserve conference room 4B", "alice")
    assert r.intents[0].name == "book_room" and r.status == Status.NEEDS_APPROVAL


def test_policies_placeholder_and_rules(tmp_path: Path) -> None:
    s = load_settings()
    pset = load_policies(s)
    assert set(pset.placeholders) == {"company_ai_policy", "data_retention", "acceptable_use"}
    (tmp_path / "real.md").write_text(
        "---\nblocked_terms: [secret project]\nescalate_terms: [lawsuit]\n---\n# Real Policy\nApproved.\n", encoding="utf-8"
    )
    s.config.policies.dir = str(tmp_path)
    s.config.policies.files = {"real": "real.md", "missing": "nope.md"}
    p2 = load_policies(s)
    real = next(d for d in p2.docs if d.key == "real")
    assert not real.placeholder and real.title == "Real Policy" and p2.blocked_terms == ["secret project"] and p2.escalate_terms == ["lawsuit"]
    assert p2.placeholders == ["missing"] and p2.find_terms("A LAWSUIT was filed", p2.escalate_terms) == ["lawsuit"]


# ---------------- scripts
def test_scripts(tmp_path: Path, offline: Container, capsys: pytest.CaptureFixture[str]) -> None:
    dbp = offline.db.path
    offline.orchestrator.handle("hello", "alice")
    assert verify_audit.main(["--db", dbp]) == 0
    assert verify_audit.main(["--db", str(tmp_path / "missing.db")]) == 1
    assert purge.main(["--db", dbp, "--days", "30", "--dry-run"]) == 0
    r = offline.orchestrator.handle("remind me to call the supplier tomorrow", "alice")
    offline.reviews.feedback(r.review_id, "rita", "up")  # type: ignore[arg-type]
    out = tmp_path / "labels.yaml"
    assert export_labels.main(["--db", dbp, "--out", str(out)]) == 0
    assert "create_task" in out.read_text(encoding="utf-8")
    assert "PASS" in capsys.readouterr().out


def test_license_gate(tmp_path: Path) -> None:
    from scripts import check_licenses

    pkgs = [
        {"Name": "good", "Version": "1", "License": "MIT License"},
        {"Name": "scipy", "Version": "1", "License": "BSD License; Copyright ... All rights reserved. " + "x" * 300},
        {"Name": "apache-text", "Version": "1", "License": "Apache License Version 2.0 ... commercial damages ... " + "y" * 300},
    ]
    src = tmp_path / "ok.json"
    src.write_text(__import__("json").dumps(pkgs), encoding="utf-8")
    out = tmp_path / "out.md"
    assert check_licenses.main(["--input", str(src), "--out", str(out)]) == 0
    assert "rejected: 0" in out.read_text(encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad.write_text(
        __import__("json").dumps([{"Name": "x", "Version": "1", "License": "Proprietary"}, {"Name": "y", "Version": "1", "License": "UNKNOWN"}]),
        encoding="utf-8",
    )
    assert check_licenses.main(["--input", str(bad)]) == 1


def test_demo_tamper_script_detects_and_leaves_live_db_alone(db: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from scripts import demo_tamper

    log = AuditLog(db)
    for i in range(4):
        log.append("request", request_id=f"r{i}", redacted_input=f"text {i}")
    live = tmp_path / "a.db"
    assert demo_tamper.main(["--db", str(live), "--copy", str(tmp_path / "copy.db")]) == 0
    out = capsys.readouterr().out
    assert "BLOCKED by the database" in out and "tampering DETECTED" in out
    assert AuditLog(Database(live)).verify().ok  # the live chain is untouched


def test_demo_tamper_script_needs_rows(tmp_path: Path) -> None:
    from scripts import demo_tamper

    assert demo_tamper.main(["--db", str(tmp_path / "missing.db")]) == 1
    Database(tmp_path / "empty.db")
    assert demo_tamper.main(["--db", str(tmp_path / "empty.db"), "--copy", str(tmp_path / "c.db")]) == 1


def test_warmup_reports_ready_and_not_ready(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from app.models import LLMClassification, LLMIntent
    from scripts import warmup

    class FakeClient:
        ready = True

        def __init__(self, *a: object, **kw: object) -> None:
            pass

        def health(self) -> tuple[bool, str]:
            return (self.ready, "ok" if self.ready else "Ollama not reachable")

        def classify(self, *a: object) -> LLMClassification:
            return LLMClassification(intents=[LLMIntent(name="schedule_meeting", confidence=0.9)], confidence=0.9)

    monkeypatch.setattr(warmup, "OllamaClient", FakeClient)
    assert warmup.main([]) == 0
    assert "READY" in capsys.readouterr().out
    FakeClient.ready = False
    assert warmup.main([]) == 1
    assert "NOT READY" in capsys.readouterr().out
