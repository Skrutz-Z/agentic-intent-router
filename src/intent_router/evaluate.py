"""End-to-end evaluation on hand-written multi-turn test cases.

Each case is a first message, optional scripted answers to follow-up questions,
and the expected outcome (status), intent and slot values. The router runs as
in production: guardrails, classifier, slot filling, policy and approvals.

Reported metrics
- outcome accuracy: final status matches (completed, pending_approval, denied...)
- intent accuracy: final intent matches, for cases that expect one
- slot accuracy: expected slot values found exactly
- follow-up questions per request, against a form that asks for every required field
- 5-fold cross-validated intent accuracy on the training examples
"""

from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import numpy as np
from sklearn.model_selection import StratifiedKFold

from .classifier import OUT_OF_SCOPE, IntentClassifier
from .config import load_intents
from .router import Router
from .schema import Status

DATA = Path(__file__).parent / "data" / "test_cases.jsonl"
REF_DATE = date(2026, 12, 16)  # test cases resolve "tomorrow" etc. against this day
ASKING = (Status.NEEDS_INFO, Status.CLARIFY_INTENT)


def load_cases(path: str | Path | None = None) -> list[dict]:
    with open(path or DATA, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def run_case(router: Router, case: dict):
    user, sid = case.get("user", "you@example.com"), case["id"]
    answers = list(case.get("answers", []))
    t0 = time.perf_counter()
    r, turns, questions = router.handle(case["text"], user, sid), 1, 0
    while r.status in ASKING:
        questions += 1
        if not answers:
            break
        r, turns = router.handle(answers.pop(0), user, sid), turns + 1
    return r, questions, (time.perf_counter() - t0) / turns


def _same(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 1e-6
    return a == b


def cross_validate(folds: int = 5, seed: int = 0) -> float:
    intents, oos = load_intents()
    texts = [e for i in intents for e in i.examples] + oos
    labels = [i.name for i in intents for _ in i.examples] + [OUT_OF_SCOPE] * len(oos)
    texts, labels = np.array(texts, dtype=object), np.array(labels)
    correct = 0
    for train, test in StratifiedKFold(folds, shuffle=True, random_state=seed).split(texts, labels):
        clf = IntentClassifier().fit(list(texts[train]), list(labels[train]))
        correct += sum(
            clf.rank(t)[0][0] == y for t, y in zip(texts[test], labels[test], strict=True)
        )
    return correct / len(texts)


def evaluate(cases: list[dict]) -> dict:
    router = Router.default(today=REF_DATE)
    intents = router.intents
    by_outcome: dict[str, list[bool]] = defaultdict(list)
    rows, failures, latencies = [], [], []
    slot_hits = slot_total = intent_hits = intent_total = 0
    asked, form = [], []
    for case in cases:
        r, questions, latency = run_case(router, case)
        latencies.append(latency)
        ok = r.status.value == case["outcome"]
        by_outcome[case["outcome"]].append(ok)
        if case.get("intent"):
            intent_total += 1
            intent_ok = r.intent == case["intent"]
            intent_hits += intent_ok
            ok = ok and intent_ok
            if case["outcome"] not in ("handoff",):
                asked.append(questions)
                form.append(len(intents[case["intent"]].required_slots))
        for k, v in (case.get("slots") or {}).items():
            slot_total += 1
            hit = _same(r.slots.get(k), v)
            slot_hits += hit
            ok = ok and hit
        rows.append(ok)
        if not ok:
            failures.append(
                {
                    "id": case["id"],
                    "text": case["text"],
                    "expected": case["outcome"],
                    "got": r.status.value,
                    "intent": r.intent,
                    "expected_intent": case.get("intent"),
                    "slots": r.slots,
                    "expected_slots": case.get("slots"),
                }
            )
    oc = Counter(c["outcome"] for c in cases)
    return {
        "cases": len(cases),
        "end_to_end_accuracy": float(np.mean(rows)),
        "outcome_accuracy": float(np.mean([x for v in by_outcome.values() for x in v])),
        "intent_accuracy": intent_hits / max(intent_total, 1),
        "slot_accuracy": slot_hits / max(slot_total, 1),
        "slots_checked": slot_total,
        "by_outcome": {
            k: {"cases": oc[k], "accuracy": float(np.mean(v))}
            for k, v in sorted(by_outcome.items())
        },
        "questions_per_request": float(np.mean(asked)),
        "form_questions_per_request": float(np.mean(form)),
        "zero_question_share": float(np.mean([q == 0 for q in asked])),
        "median_latency_ms": float(np.median(latencies) * 1000),
        "cv_intent_accuracy": cross_validate(),
        "failures": failures,
    }


def to_markdown(m: dict) -> str:
    lines = [
        "# Evaluation results",
        "",
        f"{m['cases']} hand-written test cases (`src/intent_router/data/test_cases.jsonl`), "
        f"reference date {REF_DATE.isoformat()}.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| End-to-end accuracy (outcome, intent and every slot correct) | "
        f"{m['end_to_end_accuracy']:.1%} |",
        f"| Outcome accuracy | {m['outcome_accuracy']:.1%} |",
        f"| Intent accuracy | {m['intent_accuracy']:.1%} |",
        f"| Slot accuracy ({m['slots_checked']} slots) | {m['slot_accuracy']:.1%} |",
        f"| Follow-up questions per request | {m['questions_per_request']:.2f} "
        f"(a form asking each required field: {m['form_questions_per_request']:.2f}) |",
        f"| Requests resolved with zero follow-ups | {m['zero_question_share']:.1%} |",
        f"| Intent accuracy, 5-fold CV on training examples | {m['cv_intent_accuracy']:.1%} |",
        f"| Median latency per message | {m['median_latency_ms']:.1f} ms |",
        "",
        "## By expected outcome",
        "",
        "| Outcome | Cases | Accuracy |",
        "|---|---|---|",
    ]
    for k, v in m["by_outcome"].items():
        lines.append(f"| `{k}` | {v['cases']} | {v['accuracy']:.1%} |")
    lines += ["", f"## Failures ({len(m['failures'])})", ""]
    if not m["failures"]:
        lines.append("None.")
    for f in m["failures"]:
        lines.append(
            f'- **{f["id"]}** "{f["text"]}": expected `{f["expected"]}`'
            f" / `{f['expected_intent']}` {f['expected_slots'] or ''}, got `{f['got']}`"
            f" / `{f['intent']}` {f['slots'] or ''}"
        )
    return "\n".join(lines) + "\n"


def main(data: str | None = None, out: str = "results") -> dict:
    m = evaluate(load_cases(data))
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "eval.json").write_text(json.dumps(m, indent=2, default=str))
    (out_dir / "eval.md").write_text(to_markdown(m))
    print(to_markdown(m))
    return m
