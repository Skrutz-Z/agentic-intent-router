"""SQLite storage. Only redacted text is ever written."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    redacted_input TEXT NOT NULL,
    status TEXT NOT NULL,
    intents TEXT NOT NULL,
    confidence REAL NOT NULL,
    route TEXT NOT NULL,
    response TEXT NOT NULL,
    clarification_round INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_requests_ts ON requests(ts);
CREATE TABLE IF NOT EXISTS pending_clarifications (
    conversation_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    redacted_text TEXT NOT NULL,
    ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    request_id TEXT NOT NULL,
    reasons TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    proposed TEXT NOT NULL,
    final_response TEXT,
    reviewer_id TEXT,
    decision_reason TEXT,
    decided_ts TEXT,
    label_feedback TEXT,
    corrected_intent TEXT
);
CREATE INDEX IF NOT EXISTS idx_reviews_status ON reviews(status);
CREATE TABLE IF NOT EXISTS labelled_examples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    request_id TEXT,
    text TEXT NOT NULL,
    intent TEXT NOT NULL,
    label TEXT NOT NULL,
    reviewer_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    request_id TEXT NOT NULL,
    review_id INTEGER,
    action_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    request_id TEXT,
    event TEXT NOT NULL,
    redacted_input TEXT,
    intents TEXT,
    confidence REAL,
    route TEXT,
    hitl_decision TEXT,
    reviewer_id TEXT,
    model TEXT,
    model_version TEXT,
    details TEXT,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_anchor (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    anchor_hash TEXT NOT NULL,
    purged_through_id INTEGER NOT NULL,
    ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_maintenance (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    allow_delete INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO audit_maintenance (id, allow_delete) VALUES (1, 0);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
WHEN (SELECT allow_delete FROM audit_maintenance WHERE id = 1) IS NOT 1
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only (use scripts/purge.py)'); END;
"""


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.conn.executescript(SCHEMA)

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self.lock:
            return self.conn.execute(sql, params)

    def query(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    def close(self) -> None:
        with self.lock:
            self.conn.close()
