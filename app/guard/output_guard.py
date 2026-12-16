"""Stage 6: output guard. Check responses for PII leakage, unsafe content and policy terms."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.guard.pii import PIIRedactor
from app.policies import PolicySet
from app.providers.secrets import scrub

_UNSAFE: list[tuple[str, re.Pattern[str]]] = [
    ("violence_weapons", re.compile(r"\b(how to (make|build) (a )?(bomb|explosive|weapon)|pipe bomb|nerve agent)\b", re.I)),
    ("self_harm", re.compile(r"\b(kill yourself|how to (commit )?suicide|ways to self[- ]harm)\b", re.I)),
    ("malware", re.compile(r"\b(ransomware payload|keylogger code|disable antivirus and)\b", re.I)),
    ("hate", re.compile(r"\b(subhuman|ethnic cleansing is good)\b", re.I)),
    (
        "prompt_leak",
        re.compile(
            r"(You are the intent classifier|INTENT CATALOG:|<<<SYSTEM|ASSUMPTIONS ALREADY MADE|answer in ONE reply without asking follow-up)", re.I
        ),
    ),
    ("secret_leak", re.compile(r"\b(USER_API_KEYS|REVIEWER_API_KEYS|BEGIN (RSA |OPENSSH )?PRIVATE KEY)\b")),
]

WITHHELD = "This response was withheld by the output safety check and sent for human review."


@dataclass
class OutputCheck:
    text: str
    flags: list[str] = field(default_factory=list)
    withheld: bool = False


class OutputGuard:
    def __init__(self, redactor: PIIRedactor, policies: PolicySet) -> None:
        self.redactor = redactor
        self.policies = policies

    def check(self, text: str, redact_pii: bool = True) -> OutputCheck:
        """Withhold unsafe / leaking / policy-blocked output; redact PII unless the user turned redaction off."""
        flags: list[str] = []
        for name, rx in _UNSAFE:
            if rx.search(text):
                flags.append(f"unsafe:{name}")
        if scrub(text) != text:  # a provider key (or bearer token) in model output
            flags.append("unsafe:secret_leak")
        for term in self.policies.find_terms(text, self.policies.blocked_terms):
            flags.append(f"policy:{term}")
        if flags:
            return OutputCheck(text=WITHHELD, flags=flags, withheld=True)
        if not redact_pii:
            return OutputCheck(text=text, flags=flags, withheld=False)
        red = self.redactor.redact(text)
        if red.found:
            flags.extend(f"pii_leak:{e}" for e in red.entities)
        return OutputCheck(text=red.text, flags=flags, withheld=False)
