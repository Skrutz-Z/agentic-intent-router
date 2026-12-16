"""Policy documents loaded through a config hook (config.yaml -> policies).

Each file may start with YAML front matter holding machine-readable rules:
    blocked_terms:  output guard withholds responses containing these
    escalate_terms: inputs containing these are routed to HITL review
Replacing a placeholder file activates the real policy with no code change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import yaml

from app.config import Settings

_FRONT = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


@dataclass
class PolicyDoc:
    key: str
    path: str
    placeholder: bool
    title: str
    blocked_terms: list[str] = field(default_factory=list)
    escalate_terms: list[str] = field(default_factory=list)
    loaded: bool = True


@dataclass
class PolicySet:
    docs: list[PolicyDoc] = field(default_factory=list)

    @property
    def placeholders(self) -> list[str]:
        return [d.key for d in self.docs if d.placeholder]

    @property
    def blocked_terms(self) -> list[str]:
        return [t for d in self.docs for t in d.blocked_terms]

    @property
    def escalate_terms(self) -> list[str]:
        return [t for d in self.docs for t in d.escalate_terms]

    def find_terms(self, text: str, terms: list[str]) -> list[str]:
        low = text.lower()
        return [t for t in terms if t and t.lower() in low]


def load_policies(settings: Settings) -> PolicySet:
    cfg = settings.config.policies
    base = settings.path(cfg.dir)
    docs: list[PolicyDoc] = []
    for key, rel in cfg.files.items():
        path = base / rel
        if not path.exists():
            docs.append(PolicyDoc(key=key, path=str(path), placeholder=True, title=key, loaded=False))
            continue
        text = path.read_text(encoding="utf-8")
        meta: dict = {}
        m = _FRONT.match(text)
        if m:
            meta = yaml.safe_load(m.group(1)) or {}
            text_body = text[m.end() :]
        else:
            text_body = text
        title_match = re.search(r"^#\s+(.+)$", text_body, re.MULTILINE)
        docs.append(
            PolicyDoc(
                key=key,
                path=str(path),
                placeholder=cfg.placeholder_marker in text,
                title=title_match.group(1).strip() if title_match else key,
                blocked_terms=[str(t) for t in meta.get("blocked_terms") or []],
                escalate_terms=[str(t) for t in meta.get("escalate_terms") or []],
            )
        )
    return PolicySet(docs=docs)
