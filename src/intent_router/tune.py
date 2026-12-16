"""Choose routing thresholds by cross-validation on the training examples only.

The test cases are never used here. For each held-out training example the
router either acts on an intent, asks a clarifying question, or rejects the
request as out of scope. The objective counts a wrong action as three times
worse than an extra question, because acting on the wrong intent is costly and
a question is cheap.
"""

from __future__ import annotations

import itertools
from datetime import date

from sklearn.model_selection import StratifiedKFold

from .classifier import OUT_OF_SCOPE, IntentClassifier
from .config import load_intents
from .router import decide_route, slot_evidence

WRONG_COST = 3.0
GRID = {
    "accept": [0.25, 0.3, 0.35, 0.4, 0.45, 0.5],
    "margin": [0.05, 0.1, 0.15, 0.2],
    "reject": [0.15, 0.2, 0.25],
    "evidence_weight": [0.0, 0.15, 0.3, 0.45],
}


def _score(outcomes: list[str]) -> float:
    n = len(outcomes)
    return (outcomes.count("right") - WRONG_COST * outcomes.count("wrong")) / n


def tune(folds: int = 5, seed: int = 0, ref: date = date(2026, 12, 16)) -> dict:
    intents, oos = load_intents()
    by_name = {i.name: i for i in intents}
    texts = [e for i in intents for e in i.examples] + oos
    labels = [i.name for i in intents for _ in i.examples] + [OUT_OF_SCOPE] * len(oos)
    held_out = []  # (true label, raw ranking, evidence per intent)
    for train, test in StratifiedKFold(folds, shuffle=True, random_state=seed).split(texts, labels):
        clf = IntentClassifier().fit([texts[i] for i in train], [labels[i] for i in train])
        for i in test:
            ev = {n: slot_evidence(texts[i], spec, ref) for n, spec in by_name.items()}
            held_out.append((labels[i], clf.rank(texts[i]), ev))

    results = []
    for accept, margin, reject, w in itertools.product(*GRID.values()):
        if reject >= accept:
            continue
        outcomes = []
        for truth, ranked, ev in held_out:
            adj = sorted(
                ((lbl, p + (0 if lbl == OUT_OF_SCOPE else w * ev[lbl])) for lbl, p in ranked),
                key=lambda x: -x[1],
            )
            action, picks = decide_route(adj, accept, margin, reject)
            if action == "accept":
                outcomes.append("right" if picks[0] == truth else "wrong")
            elif action == "reject":
                outcomes.append("right" if truth == OUT_OF_SCOPE else "wrong")
            else:
                outcomes.append("ask")
        results.append(
            {
                "accept": accept,
                "margin": margin,
                "reject": reject,
                "evidence_weight": w,
                "score": _score(outcomes),
                "auto_right": outcomes.count("right") / len(outcomes),
                "auto_wrong": outcomes.count("wrong") / len(outcomes),
                "asked": outcomes.count("ask") / len(outcomes),
            }
        )
    results.sort(key=lambda r: -r["score"])
    no_evidence = max((r for r in results if r["evidence_weight"] == 0), key=lambda r: r["score"])
    return {
        "best": results[0],
        "best_without_evidence": no_evidence,
        "n": len(held_out),
        "top5": results[:5],
    }


if __name__ == "__main__":  # pragma: no cover
    import json

    print(json.dumps(tune(), indent=2))
