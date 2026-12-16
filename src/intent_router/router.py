"""The router: an agent loop that turns one free-text request into an action.

For each message it runs a fixed pipeline, and every step is audited:

    guardrails -> classify intent -> extract slots -> ask for what's missing
    -> policy check -> (human approval) -> execute tool

Design goals:
- **Few follow-ups.** Slots are pulled from the first message; anything still
  missing is asked for in ONE combined question. Ambiguous intents get a single
  either/or question. After ``max_followups`` questions the request goes to a
  human agent instead of looping.
- **Compliance by construction.** Policy runs before every action, risky
  actions wait in an approval queue, requesters can't approve themselves, and
  the audit log is hash-chained and PII-redacted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .approvals import ApprovalQueue
from .audit import AuditLog
from .classifier import OUT_OF_SCOPE, IntentClassifier
from .config import load_intents, load_policy
from .guardrails import check_input
from .policy import PolicyEngine
from .schema import IntentSpec, Response, Status
from .slots import extract_slots
from .tools import ToolRegistry, default_tools

_CANCEL = re.compile(r"^\s*(cancel|never\s*mind|nevermind|forget it|stop|abort)\b", re.I)
_FIRST = re.compile(r"\b(1|one|first|former|the first)\b", re.I)
_SECOND = re.compile(r"\b(2|two|second|latter|the second)\b", re.I)
_STOP = {"a", "an", "the", "to", "of", "for", "my", "it", "is", "do", "want", "i", "and", "or"}
# Slot types that are evidence for an intent when found in the text. Free text
# is excluded because it always "matches".
EVIDENCE_TYPES = {"enum", "amount", "ticket_id", "date", "time", "duration_days"}


def slot_evidence(text: str, intent: IntentSpec, ref: date) -> float:
    """Share of an intent's required, checkable slots that the text already fills."""
    specs = [s for s in intent.required_slots if s.type in EVIDENCE_TYPES]
    if not specs:
        return 0.0
    found = extract_slots(text, intent, ref)
    return sum(s.name in found for s in specs) / len(specs)


def decide_route(ranked: list[tuple[str, float]], accept: float, margin: float, reject: float):
    """Turn a ranked list into ("accept", [intent]), ("clarify", [a, b]) or ("reject", [])."""
    top, p_top = ranked[0]
    real = [(lbl, p) for lbl, p in ranked if lbl != OUT_OF_SCOPE]
    (l1, p1), (l2, p2) = real[0], real[1]
    if top == OUT_OF_SCOPE and p_top - p1 >= margin:
        return "reject", []
    if p1 >= accept and p1 - max(p2, p_top if top == OUT_OF_SCOPE else 0) >= margin:
        return "accept", [l1]
    if p1 < reject:
        return "reject", []
    return "clarify", [l1, l2]


@dataclass
class Session:
    user: str
    state: str = "idle"  # idle | awaiting_intent | awaiting_slots
    intent: str | None = None
    confidence: float | None = None
    slots: dict = field(default_factory=dict)
    asked: list[str] = field(default_factory=list)
    followups: int = 0
    candidates: list[str] = field(default_factory=list)
    pending_text: str = ""


class Router:
    def __init__(
        self,
        intents: list[IntentSpec],
        policy: PolicyEngine,
        classifier=None,
        out_of_scope: list[str] | tuple[str, ...] = (),
        tools: ToolRegistry | None = None,
        audit: AuditLog | None = None,
        approvals: ApprovalQueue | None = None,
        # Defaults chosen by cross-validation on the training examples (see tune.py).
        accept: float = 0.35,
        margin: float = 0.1,
        reject: float = 0.25,
        evidence_weight: float = 0.3,
        max_followups: int = 2,
        today: date | None = None,
    ):
        self.intents = {i.name: i for i in intents}
        self.classifier = classifier or IntentClassifier.from_intents(intents, list(out_of_scope))
        self.policy = policy
        self.tools = tools or default_tools()
        self.audit = audit or AuditLog()
        self.approvals = approvals or ApprovalQueue()
        self.accept, self.margin, self.reject = accept, margin, reject
        self.evidence_weight = evidence_weight
        self.max_followups = max_followups
        self._today = today
        self.sessions: dict[str, Session] = {}
        missing = [i.tool for i in intents if i.tool not in self.tools]
        if missing:
            raise ValueError(f"no tool registered for: {missing}")

    @classmethod
    def default(cls, **kwargs) -> Router:
        """Router with the bundled demo intents and policies."""
        intents, oos = load_intents()
        return cls(intents, load_policy(), out_of_scope=oos, **kwargs)

    @property
    def today(self) -> date:
        return self._today or date.today()

    # ------------------------------------------------------------------ public

    def handle(self, text: str, user: str, session_id: str | None = None) -> Response:
        """Process one user message and return what the router did."""
        sid = session_id or user
        s = self.sessions.setdefault(sid, Session(user))
        self.audit.append("message", session=sid, user=user, text=text)

        guard = check_input(text)
        if guard.blocked:
            self.audit.append("blocked", session=sid, user=user, reasons=guard.reasons)
            self._reset(sid)
            return Response(Status.BLOCKED, guard.message, policy={"reasons": guard.reasons})

        if s.state != "idle" and _CANCEL.search(text):
            self.audit.append("cancelled", session=sid, user=user, intent=s.intent)
            self._reset(sid)
            return Response(Status.CANCELLED, "Okay, I've cancelled that request.")
        if s.state == "awaiting_intent":
            return self._resolve_intent(sid, s, text)
        if s.state == "awaiting_slots":
            return self._continue_slots(sid, s, text)
        return self._new_request(sid, s, text)

    def decide_approval(
        self, approval_id: int, approver: str, approve: bool, note: str = ""
    ) -> Response:
        """A human approves or rejects a pending action; approved actions run now."""
        a = self.approvals.decide(approval_id, approver, approve, note)
        self.audit.append(
            "approval_decided",
            approval_id=approval_id,
            approver=approver,
            status=a.status,
            note=note,
        )
        if a.status == "rejected":
            msg = f"Request #{approval_id} was rejected by {approver}." + (
                f" {note}" if note else ""
            )
            return Response(
                Status.DENIED, msg, intent=a.intent, slots=a.slots, approval_id=approval_id
            )
        result = self.tools.run(self.intents[a.intent].tool, a.slots, a.requester)
        self.audit.append(
            "executed",
            user=a.requester,
            intent=a.intent,
            slots=a.slots,
            approval_id=approval_id,
            result=result,
        )
        return Response(
            Status.COMPLETED,
            result["message"],
            intent=a.intent,
            slots=a.slots,
            approval_id=approval_id,
            result=result,
        )

    def rank(self, text: str) -> list[tuple[str, float]]:
        """Classifier probabilities plus a bonus for slots the text already fills.

        "get me the zoom app" is short and the model is unsure, but "zoom" is in the
        software catalogue and nowhere else, so request_software gains evidence.
        """
        ranked = self.classifier.rank(text)
        if not self.evidence_weight:
            return ranked
        scored = [
            (
                lbl,
                p
                if lbl == OUT_OF_SCOPE
                else p + self.evidence_weight * slot_evidence(text, self.intents[lbl], self.today),
            )
            for lbl, p in ranked
        ]
        return sorted(scored, key=lambda x: -x[1])

    # ----------------------------------------------------------------- stages

    def _new_request(self, sid: str, s: Session, text: str) -> Response:
        ranked = self.rank(text)
        self.audit.append(
            "classified", session=sid, ranking=[(lbl, round(p, 3)) for lbl, p in ranked[:3]]
        )
        action, picks = decide_route(ranked, self.accept, self.margin, self.reject)
        if action == "reject":
            return self._out_of_scope(sid)
        probs = dict(self.classifier.rank(text))  # report the model's own probability
        if action == "accept":
            return self._start_intent(sid, s, picks[0], probs[picks[0]], text)
        l1, l2 = picks
        p1 = probs[l1]
        s.state, s.candidates, s.pending_text = "awaiting_intent", [l1, l2], text
        s.followups += 1
        a, b = self.intents[l1].label, self.intents[l2].label
        self.audit.append("clarify_intent", session=sid, candidates=[l1, l2])
        return Response(
            Status.CLARIFY_INTENT,
            f"Just to check: do you want to (1) {a} or (2) {b}?",
            confidence=p1,
            candidates=[l1, l2],
        )

    def _is_new_topic(self, text: str, exclude: str | None) -> bool:
        """Is a reply to our question really a different request?

        Needs strong evidence: high model confidence or a slot that only the new
        intent uses. A vague reply like "something" must not hijack the request.
        """
        top, p_raw = self.classifier.rank(text)[0]
        if top in (OUT_OF_SCOPE, exclude):
            return False
        evidence = slot_evidence(text, self.intents[top], self.today)
        return p_raw >= 0.6 or (evidence > 0 and p_raw >= self.accept)

    def _resolve_intent(self, sid: str, s: Session, text: str) -> Response:
        c1, c2 = s.candidates
        choice = None
        if _FIRST.search(text) and not _SECOND.search(text):
            choice = c1
        elif _SECOND.search(text) and not _FIRST.search(text):
            choice = c2
        else:
            words = set(re.findall(r"[a-z]+", text.lower())) - _STOP
            overlap = {
                c: len(words & (set(self.intents[c].label.split()) | set(c.split("_"))) - _STOP)
                for c in (c1, c2)
            }
            evidence = {c: slot_evidence(text, self.intents[c], self.today) for c in (c1, c2)}
            if overlap[c1] != overlap[c2]:
                choice = max(overlap, key=overlap.get)
            elif evidence[c1] != evidence[c2]:  # e.g. a ticket number answers "which one?"
                choice = max(evidence, key=evidence.get)
            else:
                probs = dict(self.classifier.rank(text))
                if max(probs[c1], probs[c2]) >= self.accept:
                    choice = c1 if probs[c1] >= probs[c2] else c2
        if choice is None:
            if self._is_new_topic(text, exclude=None):  # a new request, not an answer
                self._reset(sid)
                return self._new_request(sid, self.sessions[sid], text)
            if s.followups >= self.max_followups:
                self.audit.append("handoff", session=sid, user=s.user, candidates=[c1, c2])
                self._reset(sid)
                return Response(
                    Status.HANDOFF,
                    "I've passed this to a service desk agent with "
                    "everything you've told me; they'll follow up shortly.",
                    candidates=[c1, c2],
                )
            s.followups += 1
            a, b = self.intents[c1].label, self.intents[c2].label
            return Response(
                Status.CLARIFY_INTENT,
                f"Sorry, I didn't catch that. Reply 1 to {a}, or 2 to {b}.",
                candidates=[c1, c2],
            )
        s.state = "idle"
        return self._start_intent(sid, s, choice, None, f"{s.pending_text} {text}")

    def _start_intent(self, sid: str, s: Session, name: str, conf, text: str) -> Response:
        intent = self.intents[name]
        s.intent, s.confidence = name, conf
        s.slots = extract_slots(text, intent, self.today)
        self.audit.append(
            "intent",
            session=sid,
            intent=name,
            confidence=None if conf is None else round(conf, 3),
            slots=s.slots,
        )
        return self._advance(sid, s)

    def _continue_slots(self, sid: str, s: Session, text: str) -> Response:
        intent = self.intents[s.intent]
        new = extract_slots(text, intent, self.today, only=s.asked)
        if not new and self._is_new_topic(text, exclude=s.intent):
            top = self.rank(text)[0][0]
            self.audit.append("topic_change", session=sid, old=s.intent, new=top)
            self._reset(sid)
            return self._new_request(sid, self.sessions[sid], text)
        specs = {sp.name: sp for sp in intent.slots}
        for name in s.asked:
            if name not in new and specs[name].type == "text":
                if len(text.split()) >= 3:  # "no" or "skip" is not a justification
                    new[name] = text.strip()
        s.slots.update(new)
        self.audit.append("slots", session=sid, intent=s.intent, filled=new)
        return self._advance(sid, s)

    def _advance(self, sid: str, s: Session) -> Response:
        intent = self.intents[s.intent]
        for spec in intent.slots:
            if spec.name not in s.slots and spec.default is not None:
                s.slots[spec.name] = spec.default
        missing = [sp for sp in intent.required_slots if sp.name not in s.slots]
        base = dict(intent=intent.name, confidence=s.confidence, slots=dict(s.slots))

        if missing:
            if s.followups >= self.max_followups:
                self.audit.append(
                    "handoff",
                    session=sid,
                    user=s.user,
                    intent=intent.name,
                    slots=s.slots,
                    missing=[m.name for m in missing],
                )
                self._reset(sid)
                return Response(
                    Status.HANDOFF,
                    "I've passed this to a service desk agent with everything you've told me; "
                    "they'll follow up shortly.",
                    missing=[m.name for m in missing],
                    **base,
                )
            s.followups += 1
            s.state, s.asked = "awaiting_slots", [m.name for m in missing]
            question = f"To {intent.label}, I need a bit more: " + " ".join(
                m.prompt for m in missing
            )
            self.audit.append("ask", session=sid, intent=intent.name, missing=s.asked)
            return Response(Status.NEEDS_INFO, question, missing=list(s.asked), **base)

        decision = self.policy.decide(intent.name, s.slots, s.user)
        self.audit.append(
            "policy",
            session=sid,
            user=s.user,
            intent=intent.name,
            slots=s.slots,
            decision=decision.to_dict(),
        )
        self._reset(sid)

        if decision.effect == "deny":
            return Response(
                Status.DENIED,
                "I can't do that. " + " ".join(decision.reasons),
                policy=decision.to_dict(),
                **base,
            )
        if decision.effect == "require_approval":
            aid = self.approvals.create(
                s.user, intent.name, s.slots, decision.reasons, decision.approver_role
            )
            self.audit.append(
                "approval_requested",
                approval_id=aid,
                user=s.user,
                intent=intent.name,
                approver_role=decision.approver_role,
            )
            who = (decision.approver_role or "an approver").replace("_", " ")
            return Response(
                Status.PENDING_APPROVAL,
                f"{' '.join(decision.reasons)} I've sent it to the {who} for review "
                f"(request #{aid}). Nothing happens until it's approved.",
                approval_id=aid,
                policy=decision.to_dict(),
                **base,
            )

        result = self.tools.run(intent.tool, s.slots, s.user)
        self.audit.append(
            "executed", session=sid, user=s.user, intent=intent.name, slots=s.slots, result=result
        )
        return Response(
            Status.COMPLETED, result["message"], result=result, policy=decision.to_dict(), **base
        )

    def _out_of_scope(self, sid: str) -> Response:
        self.audit.append("out_of_scope", session=sid)
        self._reset(sid)
        labels = [i.label for i in self.intents.values()]
        return Response(
            Status.OUT_OF_SCOPE,
            "I can't help with that here. I can " + ", ".join(labels[:-1]) + f" or {labels[-1]}.",
        )

    def _reset(self, sid: str) -> None:
        user = self.sessions[sid].user
        self.sessions[sid] = Session(user)
