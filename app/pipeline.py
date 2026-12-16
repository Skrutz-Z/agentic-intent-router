"""Orchestrator: input guard -> understanding -> follow-up policy -> handlers -> output guard -> HITL/audit."""

from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from app import __version__
from app.audit import AuditLog, utcnow
from app.config import Settings
from app.followup import SlotPlan, build_question, label, resolve_slots
from app.guard.input_guard import InputGuard, InputGuardResult
from app.guard.output_guard import OutputGuard
from app.handlers import HANDLERS, HandlerContext
from app.hitl import ReviewQueue
from app.models import GuardSummary, HandlerResult, IntentPrediction, RouteResponse, Status
from app.registry import Registry
from app.storage import Database
from app.understanding.classifier import IntentUnderstanding, Understanding
from app.understanding.llm import LLMClient, LLMStatus
from app.understanding.segmenter import segment
from app.understanding.slots import extract_slots

log = logging.getLogger(__name__)


class Orchestrator:
    def __init__(
        self,
        settings: Settings,
        registry: Registry,
        input_guard: InputGuard,
        output_guard: OutputGuard,
        understanding: IntentUnderstanding,
        llm: LLMClient | None,
        status: LLMStatus,
        db: Database,
        audit: AuditLog,
        reviews: ReviewQueue,
        demo_data: dict[str, Any],
        embedder_name: str,
        now_fn: Callable[[], datetime] = datetime.now,
    ) -> None:
        self.settings = settings
        self.cfg = settings.config
        self.registry = registry
        self.input_guard = input_guard
        self.output_guard = output_guard
        self.understanding = understanding
        self.llm = llm
        self.status = status
        self.db = db
        self.audit = audit
        self.reviews = reviews
        self.demo_data = demo_data
        self.embedder_name = embedder_name
        self.now_fn = now_fn
        reg_path = settings.path(self.cfg.app.registry_path)
        digest = hashlib.sha256(Path(reg_path).read_bytes()).hexdigest()[:8] if Path(reg_path).exists() else "n/a"
        self.model_version = f"app {__version__}; registry {digest}"

    # ------------------------------------------------------------------ helpers
    def _model(self, used_llm: bool) -> str:
        name = f"embed:{self.embedder_name}"
        return f"{name} | llm:{self.llm.model}" if used_llm and self.llm else name

    def _pending_clarification(self, conversation_id: str) -> str | None:
        rows = self.db.query("SELECT redacted_text FROM pending_clarifications WHERE conversation_id = ?", (conversation_id,))
        if not rows:
            return None
        self.db.execute("DELETE FROM pending_clarifications WHERE conversation_id = ?", (conversation_id,))
        return str(rows[0]["redacted_text"])

    def _persist(self, resp: RouteResponse, user_id: str, redacted: str, clar_round: bool) -> None:
        self.db.execute(
            "INSERT INTO requests (id, ts, conversation_id, user_id, redacted_input, status, intents, confidence, route, response, "
            "clarification_round, latency_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                resp.request_id,
                utcnow(),
                resp.conversation_id,
                user_id,
                redacted,
                resp.status.value,
                json.dumps([p.name for p in resp.intents]),
                resp.confidence,
                resp.route,
                resp.model_dump_json(),
                int(clar_round),
                resp.latency_ms,
            ),
        )

    def _finish(
        self,
        resp: RouteResponse,
        user_id: str,
        redacted: str,
        clar_round: bool,
        t0: float,
        used_llm: bool,
        proposed_actions: list[dict[str, Any]] | None = None,
        details: dict[str, Any] | None = None,
    ) -> RouteResponse:
        resp.latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        if resp.status == Status.NEEDS_APPROVAL and self.cfg.hitl.enabled:
            resp.review_id = self.reviews.enqueue(
                resp.request_id,
                resp.review_reasons,
                {
                    "message": resp.message,
                    "actions": proposed_actions or [],
                    "intents": [p.name for p in resp.intents],
                    "confidence": resp.confidence,
                    "route": resp.route,
                    "redacted_input": redacted,
                    "assumptions": resp.assumptions,
                    "guard": resp.guard.model_dump(),
                },
            )
        self._persist(resp, user_id, redacted, clar_round)
        self.audit.append(
            "request",
            request_id=resp.request_id,
            redacted_input=redacted,
            intents=[p.name for p in resp.intents],
            confidence=resp.confidence,
            route=resp.route,
            hitl_decision="queued"
            if resp.review_id
            else ("clarification_requested" if resp.status == Status.NEEDS_CLARIFICATION else "not_required"),
            reviewer_id=None,
            model=self._model(used_llm),
            model_version=self.model_version,
            details={
                "status": resp.status.value,
                "review_reasons": resp.review_reasons,
                "pii_types": resp.guard.pii_redacted,
                "injection_score": resp.guard.injection_score,
                "llm_online": resp.llm_online,
                "user_id": user_id,
                "conversation_id": resp.conversation_id,
                "clarification_round": clar_round,
                **(details or {}),
            },
        )
        return resp

    # ------------------------------------------------------------------ main
    def handle(self, text: str, user_id: str, conversation_id: str | None = None) -> RouteResponse:
        t0 = time.perf_counter()
        request_id = uuid.uuid4().hex
        conv = conversation_id or uuid.uuid4().hex[:16]
        g: InputGuardResult = self.input_guard.check(text)
        guard = GuardSummary(
            pii_redacted=g.pii_entities,
            injection_score=g.injection.score,
            injection_suspected=g.injection.suspected,
            injection_rules=g.injection.rules,
        )

        pending = self._pending_clarification(conv) if conversation_id else None
        clar_round = pending is not None
        work_text = f"{pending}\n{g.redacted}" if pending else g.redacted
        llm_online = self.status.online

        base = {"request_id": request_id, "conversation_id": conv, "llm_online": llm_online, "guard": guard}

        # ---- injection: never execute, escalate to HITL
        if g.injection.suspected and self.cfg.hitl.escalate_on_injection:
            resp = RouteResponse(
                **base,
                status=Status.NEEDS_APPROVAL,
                message="This request was held for security review because it looks like an attempt to override the assistant's "
                "rules or extract protected data. A reviewer will look at it.",
                intents=[],
                confidence=0.0,
                route="blocked:injection",
                review_reasons=["injection_suspected"],
            )
            return self._finish(resp, user_id, work_text, clar_round, t0, False, details={"injection_rules": g.injection.rules})

        # ---- understand
        seg = segment(work_text)
        und: Understanding = self.understanding.understand(seg, allow_llm=True)
        now = self.now_fn()

        plans: list[SlotPlan] = []
        for i, pred in enumerate(und.predictions):
            spec = self.registry.get(pred.name)
            extracted = extract_slots(spec, pred.clause or seg.instruction, seg.payload, work_text, now)
            plans.append(
                resolve_slots(spec, pred.clause, extracted, und.llm_slots.get(pred.name), i > 0, und.confidence, self.cfg.routing, clar_round)
            )

        assumptions: list[str] = []
        if und.confidence < self.cfg.routing.route_threshold and und.predictions[0].name != self.registry.fallback:
            alts = [a for a in und.alternatives if a != und.predictions[0].name][:1]
            also = f" (I also considered: {label(alts[0])})" if alts else ""
            assumptions.append(f"Interpreted your request as: {', '.join(label(p.name) for p in und.predictions)}{also}.")
        if und.llm_error:
            assumptions.append("The language model didn't respond in time, so routing used the fast embedding matcher only.")

        asks = [m for p in plans for m in p.ask]
        route_kind = "hybrid" if und.used_llm else ("fallback" if und.predictions[0].source == "fallback" else "semantic")
        route = f"{route_kind}:" + "+".join(p.name for p in und.predictions)
        used_llm = und.used_llm

        # ---- one combined clarifying question
        if asks:
            clar = build_question(asks, und.alternatives, low_confidence=und.confidence < self.cfg.routing.clarify_threshold)
            self.db.execute(
                "INSERT OR REPLACE INTO pending_clarifications (conversation_id, request_id, redacted_text, ts) VALUES (?, ?, ?, ?)",
                (conv, request_id, work_text, utcnow()),
            )
            resp = RouteResponse(
                **base,
                status=Status.NEEDS_CLARIFICATION,
                message=clar.question,
                intents=und.predictions,
                confidence=und.confidence,
                clarification=clar,
                assumptions=assumptions + [a for p in plans for a in p.assumptions],
                route=f"clarify:{route}",
                used_llm=used_llm,
            )
            return self._finish(resp, user_id, work_text, clar_round, t0, used_llm)

        # ---- execute handlers (compound requests pass context forward)
        ctx = HandlerContext(llm=self.llm, status=self.status, demo_data=self.demo_data, now=now, max_tokens=self.cfg.llm.generate_max_tokens)
        results: list[HandlerResult] = []
        reasons: list[str] = []
        for plan in plans:
            spec = self.registry.get(plan.intent)
            handler = HANDLERS[spec.handler]
            try:
                res = handler(spec, plan.slots, plan.clause or seg.instruction, ctx)
            except Exception as exc:  # pragma: no cover - defensive: never dead-end
                log.exception("handler %s failed", spec.handler)
                res = HandlerResult(
                    intent=spec.name,
                    output="Something went wrong handling this part; a reviewer will follow up.",
                    needs_review=True,
                    review_reason=f"handler_error:{type(exc).__name__}",
                )
            res.assumptions = plan.assumptions + res.assumptions
            checked = self.output_guard.check(res.output)
            res.output = checked.text
            guard.output_flags.extend(checked.flags)
            if checked.withheld:
                res.needs_review, res.review_reason = True, "output_guard"
            for act in res.actions:
                act.payload = json.loads(self.output_guard.check(json.dumps(act.payload)).text) if act.payload else act.payload
            ctx.previous.append(res)
            results.append(res)
            if res.needs_review and res.review_reason:
                reasons.append(res.review_reason)
            if spec.risk_level == "high" and self.cfg.hitl.escalate_on_high_risk:
                reasons.append("high_risk")
            needs_approval = spec.side_effects or any(a.requires_approval for a in res.actions)
            if needs_approval and res.actions and self.cfg.hitl.escalate_on_side_effects:
                reasons.append("side_effects")
        if und.used_llm and und.risk_level == "high" and self.cfg.hitl.escalate_on_high_risk:
            reasons.append("high_risk")
        if g.policy_escalations:
            reasons.append("policy_escalation")
        if self.cfg.hitl.escalate_on_low_confidence:
            if und.confidence < self.cfg.routing.escalation_threshold:
                reasons.append("low_confidence")
            elif not llm_online and und.confidence < self.cfg.routing.route_threshold:
                reasons.append("low_confidence_llm_offline")
            elif und.llm_error and und.confidence < self.cfg.routing.route_threshold:
                reasons.append("llm_timeout_low_confidence")
        if ctx.llm_errors:
            assumptions.append("The language model was unavailable for part of this request; a simpler method was used.")
        reasons = list(dict.fromkeys(reasons))

        status = Status.NEEDS_APPROVAL if reasons and self.cfg.hitl.enabled else Status.ANSWERED
        parts = []
        for r in results:
            prefix = f"[{label(r.intent).capitalize()}]\n" if len(results) > 1 else ""
            parts.append(prefix + r.output)
        message = "\n\n".join(parts)
        if status == Status.NEEDS_APPROVAL:
            if "side_effects" in reasons or "high_risk" in reasons:
                message += "\n\n⏳ This needs a reviewer's approval before anything is sent or created."
            elif any(r.startswith("low_confidence") or r.startswith("llm_timeout") for r in reasons):
                message += "\n\n⏳ Provisional answer: a reviewer will confirm it."
            else:
                message += "\n\n⏳ Queued for human review."

        all_assumptions = assumptions + [a for r in results for a in r.assumptions]
        resp = RouteResponse(
            **base,
            status=status,
            message=message,
            intents=[IntentPrediction(**p.model_dump()) for p in und.predictions],
            confidence=round(und.confidence, 4),
            results=results,
            assumptions=list(dict.fromkeys(all_assumptions)),
            route=route,
            review_reasons=reasons,
            used_llm=used_llm,
        )
        actions = [a.model_dump() for r in results for a in r.actions]
        return self._finish(
            resp,
            user_id,
            work_text,
            clar_round,
            t0,
            used_llm,
            proposed_actions=actions,
            details={"llm_error": und.llm_error, "reasoning": und.reasoning},
        )

    # ------------------------------------------------------------------ metrics
    def metrics(self) -> dict[str, Any]:
        rows = self.db.query(
            "SELECT COALESCE(json_extract(response, '$.initial_status'), json_extract(response, '$.status')) AS initial_status, clarification_round, latency_ms FROM requests"
        )
        first = [r for r in rows if not r["clarification_round"]]
        total = len(first)
        followups = sum(1 for r in first if r["initial_status"] == Status.NEEDS_CLARIFICATION.value)
        escalations = sum(1 for r in rows if r["initial_status"] == Status.NEEDS_APPROVAL.value)
        lat = sorted(r["latency_ms"] for r in rows)

        def pct(p: float) -> float:
            return round(lat[min(len(lat) - 1, int(p * len(lat)))], 1) if lat else 0.0

        pending = self.db.query("SELECT COUNT(*) AS n FROM reviews WHERE status = 'pending'")[0]["n"]
        return {
            "requests_total": len(rows),
            "first_turn_requests": total,
            "follow_up_rate": round(followups / total, 4) if total else 0.0,
            "escalation_rate": round(escalations / len(rows), 4) if rows else 0.0,
            "pending_reviews": pending,
            "latency_p50_ms": pct(0.5),
            "latency_p95_ms": pct(0.95),
        }
