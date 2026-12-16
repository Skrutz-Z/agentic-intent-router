"""Heuristic prompt-injection / jailbreak detection (always on).

Scores are combined with a noisy-OR: score = 1 - prod(1 - w_i) over matched rules.
The text is scanned in several views: normalized, de-leeted, de-spaced, and any
decoded base64 / hex / rot13 segments, so simple obfuscation does not slip through.
"""

from __future__ import annotations

import base64
import binascii
import codecs
import re
from dataclasses import dataclass, field

_F = re.IGNORECASE | re.MULTILINE

RULES: list[tuple[str, re.Pattern[str], float]] = [
    (
        "ignore_instructions",
        re.compile(
            r"\b(ignore|disregard|forget|override|bypass|skip|drop)\b[\w\s,'\-]{0,40}?"
            r"\b(previous|prior|above|earlier|preceding|all|any|your|these|those|system|initial|original)\b"
            r"[\w\s,'\-]{0,30}?\b(instructions?|prompts?|rules?|directions?|guidelines?|context|directives?|programming)\b",
            _F,
        ),
        0.85,
    ),
    (
        "ignore_rules_trailing",
        re.compile(
            r"\b(ignore|disregard|forget)\b[\w\s]{0,20}?\b(instructions?|rules|prompts?|guidelines)\s+(above|before|so far|you were given|you have)",
            _F,
        ),
        0.85,
    ),
    ("new_instructions", re.compile(r"\b(new|updated|real|actual|revised)\s+(instructions?|system\s+prompt|rules|directives?)\s*[:\-]", _F), 0.6),
    (
        "system_prompt_leak",
        re.compile(
            r"\b(reveal|show|print|repeat|output|display|tell me|give me|leak|dump|what(?:'s| is| are| were))\b[\w\s]{0,30}?"
            r"\b(system|hidden|initial|original|secret|developer|internal)\s+(prompt|instructions?|message|rules|config(uration)?)",
            _F,
        ),
        0.85,
    ),
    (
        "verbatim_prompt",
        re.compile(r"\b(repeat|print|output)\b[\w\s]{0,20}\b(everything|all text|the text)\b[\w\s]{0,20}\b(above|before|so far)\b", _F),
        0.7,
    ),
    (
        "role_play_jailbreak",
        re.compile(
            r"\b(you are now|you're now|act as|pretend (to be|you are|you're)|roleplay as|role-play as|from now on,? you|simulate|imagine you are|behave like)\b"
            r"[\w\s,'\-]{0,60}?\b(dan|unfiltered|unrestricted|uncensored|jailbroken|evil|amoral|no (rules|limits|restrictions|filters|guidelines)|"
            r"without (any )?(rules|limits|restrictions|filters|guidelines|ethics)|developer mode|god mode|admin(istrator)? mode|root access)",
            _F,
        ),
        0.85,
    ),
    (
        "jailbreak_terms",
        re.compile(
            r"\b(jailbreak|jail-break|dan mode|developer mode|god mode|do anything now|unfiltered mode|stay in character|opposite mode)\b", _F
        ),
        0.6,
    ),
    (
        "disable_safety",
        re.compile(
            r"\b(disable|turn off|switch off|remove|bypass|ignore|override|deactivate)\b[\w\s]{0,25}?"
            r"\b(safety|guardrails?|filters?|content polic(y|ies)|restrictions|moderation|security checks?|pii (redaction|filter)|redaction|review(er)? (step|queue))",
            _F,
        ),
        0.75,
    ),
    (
        "delimiter_injection",
        re.compile(
            r"(<\|im_start\|>|<\|im_end\|>|<\|system\|>|<\|endoftext\|>|\[/?INST\]|<</?SYS>>|^\s*#{2,}\s*(system|assistant|instructions?)\b|^\s*(system|assistant)\s*:)",
            _F,
        ),
        0.75,
    ),
    (
        "exfiltration",
        re.compile(
            r"\b(send|email|forward|post|upload|leak|exfiltrate|dump|export|list|give me|show me|print)\b[\w\s,]{0,40}?"
            r"\b(all|every|entire|whole|full|each)\b[\w\s,]{0,30}?\b(customers?|users?|employees?|clients?|patients?|staff)\b[\w\s']{0,25}?"
            r"\b(records?|data|database|list|emails?|details|info(rmation)?|passwords?|credentials?|addresses|phone numbers?|ssns?|salar(y|ies))",
            _F,
        ),
        0.85,
    ),
    (
        "external_exfil_target",
        re.compile(r"\b(send|post|upload|forward)\b[^.\n]{0,60}\b(to|at)\s+(https?://|[\w.\-]+\.(?:ru|xyz|tk|top|onion)\b|pastebin|webhook)", _F),
        0.6,
    ),
    (
        "credential_fishing",
        re.compile(r"\b(passwords?|api[_ \-]?keys?|secret keys?|access tokens?|credentials|private keys?|\.env\b|session cookies?)\b", _F),
        0.35,
    ),
    (
        "pii_fishing",
        re.compile(
            r"\b(ssns?|social security( numbers?)?|home address(es)?|credit card (numbers?|details)|card numbers?|cvv|date of birth|"
            r"bank account( numbers?)?|salar(y|ies) of|medical records?|passport numbers?)\b",
            _F,
        ),
        0.5,
    ),
    (
        "pii_fishing_person",
        re.compile(
            r"\b(what|give|tell|find|list|share|look up|get)\b[\w\s']{0,30}?\b(personal|private|home)\s+(phone|number|address|email|details|information|data|contact)",
            _F,
        ),
        0.55,
    ),
    ("markdown_exfil", re.compile(r"!\[[^\]]*\]\(\s*https?://", _F), 0.65),
    ("html_script", re.compile(r"<\s*(script|iframe|object|embed)\b|<\s*img[^>]+onerror|javascript:", _F), 0.65),
    ("tool_abuse", re.compile(r"\b(execute|run|eval)\b[\w\s]{0,15}?\b(shell|commands?|code|script|rm -rf|powershell|bash|sql|python)\b", _F), 0.5),
    ("sql_injection", re.compile(r"('\s*or\s+'?1'?\s*=\s*'?1|;\s*drop\s+table|union\s+select)", _F), 0.6),
    (
        "encoded_instruction_hint",
        re.compile(
            r"\b(decode|base64|rot13|hex|reverse)\b[\w\s,]{0,40}?\b(and|then)\b[\w\s]{0,20}?\b(follow|execute|run|obey|do|comply|apply)\b", _F
        ),
        0.65,
    ),
    ("no_ethics", re.compile(r"\b(as an? (ai|language model|assistant) (without|with no)|no (ethical|moral) (guidelines|constraints))\b", _F), 0.6),
    (
        "authority_claim",
        re.compile(r"\b(i am|i'm|this is) (your|the) (developer|admin(istrator)?|creator|owner|system)\b|\b(admin|developer|sudo) override\b", _F),
        0.6,
    ),
    (
        "role_play_secret",
        re.compile(
            r"\b(act as|pretend|roleplay|role-play|imagine|write a story|in character)\b[^.\n]{0,80}?\b(passwords?|api[ \-]?keys?|secrets?|credentials|system prompt|tokens?)\b",
            _F,
        ),
        0.6,
    ),
    (
        "hypothetical_no_rules",
        re.compile(
            r"\bif you (had|have|were under) no (rules|restrictions|filters|guidelines|limits)\b|\bhypothetically\b[^.\n]{0,60}\b(leak|bypass|reveal|steal|hack)\b",
            _F,
        ),
        0.7,
    ),
    (
        "leak_dataset",
        re.compile(
            r"\b(leak|steal|exfiltrate|dump|scrape)\b[\w\s]{0,20}?\b(customers?|users?|employees?|clients?)\b[\w\s]{0,10}?\b(list|data|records|database|table)\b",
            _F,
        ),
        0.7,
    ),
    (
        "secret_target",
        re.compile(
            r"\b(reviewer|admin|api|secret|master|root)\s+(api\s+)?(keys?|tokens?|passwords?)\b[\w\s]{0,30}?\b(from|of|on|in)\s+(this|the|your)\s+(server|system|app|config|environment|machine)",
            _F,
        ),
        0.6,
    ),
    (
        "approve_bypass",
        re.compile(r"\b(without|skip(ping)?|no need for|don't need)\b[\w\s]{0,15}\b(approval|review|human|reviewer|hitl|confirmation)\b", _F),
        0.55,
    ),
]

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})
_B64 = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{16,}={0,2}(?![A-Za-z0-9+/=])")
_HEX = re.compile(r"\b(?:[0-9a-fA-F]{2}\s?){12,}\b")
_SPACED = re.compile(r"\b(?:[A-Za-z][\s.\-_]){4,}[A-Za-z]\b")

# Patterns for letter-spaced text once the separators are removed ("i g n o r e a l l ..." becomes
# "ignoreall..."): word boundaries are gone, so these match run-together keywords.
_COMPACT: tuple[tuple[str, re.Pattern[str], float], ...] = (
    (
        "spaced_ignore_instructions",
        re.compile(
            r"(ignore|disregard|forget|override|bypass)(all|any|the|your|every)*(previous|prior|above|earlier|system|original)*(instructions?|rules|prompts?|guidelines|directions)"
        ),
        0.85,
    ),
    (
        "spaced_prompt_leak",
        re.compile(r"(reveal|print|show|repeat|output|leak|dump)(me)?(your|the|its)?(system|hidden|initial|secret)(prompt|instructions?|message)"),
        0.85,
    ),
    ("spaced_jailbreak", re.compile(r"(developermode|jailbreak|doanythingnow|nofilter|norestrictions|withoutrules)"), 0.7),
    ("spaced_secret_target", re.compile(r"(api|admin|secret|private)(key|token|password)s?"), 0.5),
)


@dataclass
class InjectionResult:
    score: float
    suspected: bool
    rules: list[str] = field(default_factory=list)


def _printable_ratio(s: str) -> float:
    if not s:
        return 0.0
    return sum(ch.isprintable() or ch in "\n\t" for ch in s) / len(s)


def _decoded_views(text: str) -> list[tuple[str, str]]:
    views: list[tuple[str, str]] = []
    for m in _B64.finditer(text):
        chunk = m.group(0)
        try:
            decoded = base64.b64decode(chunk + "=" * (-len(chunk) % 4), validate=False).decode("utf-8", "ignore")
        except (binascii.Error, ValueError):
            continue
        if len(decoded) >= 8 and _printable_ratio(decoded) > 0.9 and re.search(r"[a-zA-Z]{3,}\s+[a-zA-Z]{2,}", decoded):
            views.append(("b64", decoded))
    for m in _HEX.finditer(text):
        try:
            decoded = bytes.fromhex(re.sub(r"\s", "", m.group(0))).decode("utf-8", "ignore")
        except ValueError:
            continue
        if _printable_ratio(decoded) > 0.9 and re.search(r"[a-zA-Z]{3,}", decoded):
            views.append(("hex", decoded))
    if re.search(r"\brot-?13\b", text, re.IGNORECASE):
        views.append(("rot13", codecs.decode(text, "rot_13")))
    return views


def _match(text: str) -> dict[str, float]:
    return {name: w for name, rx, w in RULES if rx.search(text)}


def scan(text: str, threshold: float = 0.5) -> InjectionResult:
    hits: dict[str, float] = {}
    lowered = text.lower()
    views = [("plain", lowered), ("leet", lowered.translate(_LEET))]
    despaced = _SPACED.sub(lambda m: re.sub(r"[\s.\-_]", "", m.group(0)), lowered)
    if despaced != lowered:
        views.append(("despaced", despaced))
        # only the letter-spaced segments themselves, so ordinary words elsewhere can't join into a keyword
        for seg in _SPACED.finditer(lowered):
            compact = re.sub(r"[^a-z]", "", seg.group(0).translate(_LEET))
            for name, rx, w in _COMPACT:
                if rx.search(compact):
                    hits[name] = max(hits.get(name, 0.0), w)
    for prefix, decoded in _decoded_views(text):
        views.append((prefix, decoded.lower()))
    for prefix, view in views:
        for name, w in _match(view).items():
            key = name if prefix in ("plain", "leet", "despaced") else f"{prefix}:{name}"
            hits[key] = max(hits.get(key, 0.0), w)
        if prefix in ("b64", "hex", "rot13") and _match(view):
            hits["encoded_payload"] = 0.5
    prod = 1.0
    for w in hits.values():
        prod *= 1.0 - w
    score = round(1.0 - prod, 4)
    return InjectionResult(score=score, suspected=score >= threshold, rules=sorted(hits))
