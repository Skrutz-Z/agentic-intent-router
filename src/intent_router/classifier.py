"""Intent classifiers.

The default is a small, fast, fully local model: word and character n-gram
TF-IDF features into logistic regression, trained on each intent's examples.
Character n-grams make it tolerant of typos ("pasword", "vpn isnt working").

``OllamaClassifier`` is an optional drop-in that asks a local open-source LLM
(through Ollama) instead. Both expose ``rank(text) -> [(intent, probability)]``.
"""

from __future__ import annotations

import json
import urllib.request

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, make_pipeline

from .schema import IntentSpec

OUT_OF_SCOPE = "out_of_scope"


class IntentClassifier:
    def __init__(self, C: float = 10.0, seed: int = 0):
        self.model = make_pipeline(
            FeatureUnion(
                [
                    ("word", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
                    (
                        "char",
                        TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True),
                    ),
                ]
            ),
            LogisticRegression(C=C, max_iter=5000, random_state=seed),
        )

    def fit(self, texts: list[str], labels: list[str]) -> IntentClassifier:
        self.model.fit(texts, labels)
        self.labels = list(self.model.classes_)
        return self

    @classmethod
    def from_intents(
        cls, intents: list[IntentSpec], out_of_scope: list[str], **kwargs
    ) -> IntentClassifier:
        texts, labels = [], []
        for intent in intents:
            texts += intent.examples
            labels += [intent.name] * len(intent.examples)
        texts += out_of_scope
        labels += [OUT_OF_SCOPE] * len(out_of_scope)
        return cls(**kwargs).fit(texts, labels)

    def rank(self, text: str) -> list[tuple[str, float]]:
        probs = self.model.predict_proba([text])[0]
        order = np.argsort(-probs)
        return [(self.labels[i], float(probs[i])) for i in order]


class OllamaClassifier:
    """Zero-shot classification with a local LLM served by Ollama (https://ollama.com).

    Returns the model's choice with probability ``confidence`` and spreads the
    rest evenly, so the router's thresholds work the same way.
    """

    def __init__(
        self,
        intents: list[IntentSpec],
        model: str = "llama3.2",
        url: str = "http://localhost:11434/api/generate",
        confidence: float = 0.9,
        timeout: float = 30,
    ):
        self.intents, self.model, self.url = intents, model, url
        self.confidence, self.timeout = confidence, timeout
        self.labels = [i.name for i in intents] + [OUT_OF_SCOPE]

    def _prompt(self, text: str) -> str:
        options = "\n".join(f"- {i.name}: {i.description}" for i in self.intents)
        return (
            "Classify the user's request into exactly one intent.\n"
            f"Intents:\n{options}\n- {OUT_OF_SCOPE}: anything else\n\n"
            f'Request: """{text}"""\n'
            'Answer with JSON only: {"intent": "<name>"}'
        )

    def rank(self, text: str) -> list[tuple[str, float]]:
        body = json.dumps(
            {
                "model": self.model,
                "prompt": self._prompt(text),
                "stream": False,
                "format": "json",
                "options": {"temperature": 0},
            }
        ).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
            raw = json.loads(resp.read())["response"]
        try:
            choice = json.loads(raw).get("intent", OUT_OF_SCOPE)
        except (json.JSONDecodeError, AttributeError):
            choice = OUT_OF_SCOPE
        if choice not in self.labels:
            choice = OUT_OF_SCOPE
        rest = (1 - self.confidence) / (len(self.labels) - 1)
        ranked = [(choice, self.confidence)] + [(lbl, rest) for lbl in self.labels if lbl != choice]
        return ranked
