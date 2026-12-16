"""Slot extraction: pull structured details out of free text with no model calls.

Every extractor takes the user's text and returns a value or ``None``. Dates are
resolved against a reference date so results are deterministic in tests.
"""

from __future__ import annotations

import difflib
import re
from datetime import date, timedelta

from .schema import IntentSpec, SlotSpec

_MONTHS = {
    m: i
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ],
        start=1,
    )
    for m in names
}
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))
_WEEKDAYS = {
    d: i
    for i, names in enumerate(
        [
            ("monday", "mon"),
            ("tuesday", "tue", "tues"),
            ("wednesday", "wed"),
            ("thursday", "thu", "thur", "thurs"),
            ("friday", "fri"),
            ("saturday", "sat"),
            ("sunday", "sun"),
        ]
    )
    for d in names
}
_WEEKDAY_RE = "|".join(sorted(_WEEKDAYS, key=len, reverse=True))
_NUMBER_WORDS = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve".split()
    )
}
_NUM = r"(\d+(?:\.\d+)?|" + "|".join(_NUMBER_WORDS) + r"|a|an)"


def _to_number(s: str) -> float:
    s = s.lower()
    if s in ("a", "an"):
        return 1
    return _NUMBER_WORDS[s] if s in _NUMBER_WORDS else float(s)


def _nearest(d: date, ref: date) -> date:
    """A date given without a year means the closest such date: "jan 5" said in
    December is next January, "dec 14" said on Dec 16 is two days ago."""
    if (ref - d).days > 182:
        return d.replace(year=d.year + 1)
    if (d - ref).days > 182:
        return d.replace(year=d.year - 1)
    return d


def parse_date(text: str, ref: date) -> str | None:
    t = text.lower()
    if re.search(r"\bday after tomorrow\b", t):
        return (ref + timedelta(days=2)).isoformat()
    if re.search(r"\btomorrow\b|\btmrw\b", t):
        return (ref + timedelta(days=1)).isoformat()
    if re.search(r"\b(today|tonight|this (morning|afternoon|evening))\b", t):
        return ref.isoformat()
    if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t):
        return date(*map(int, m.groups())).isoformat()
    if m := re.search(rf"\b({_MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", t):
        return _nearest(date(ref.year, _MONTHS[m.group(1)], int(m.group(2))), ref).isoformat()
    if m := re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH_RE})\b", t):
        return _nearest(date(ref.year, _MONTHS[m.group(2)], int(m.group(1))), ref).isoformat()
    if m := re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", t):
        month, day, year = int(m.group(1)), int(m.group(2)), m.group(3)
        if year:
            y = int(year) + (2000 if len(year) == 2 else 0)
            return date(y, month, day).isoformat()
        return _nearest(date(ref.year, month, day), ref).isoformat()
    if m := re.search(rf"\b(next\s+)?({_WEEKDAY_RE})\b", t):
        ahead = (_WEEKDAYS[m.group(2)] - ref.weekday()) % 7 or 7
        return (ref + timedelta(days=ahead)).isoformat()
    if re.search(r"\bnext week\b", t):
        return (ref + timedelta(days=7 - ref.weekday())).isoformat()
    return None


def parse_time(text: str) -> str | None:
    t = text.lower()
    if re.search(r"\b(noon|midday)\b", t):
        return "12:00"
    if m := re.search(r"\b(\d{1,2})(?::([0-5]\d))?\s*([ap])\.?m\.?(?![a-z])", t):
        h, mins = int(m.group(1)) % 12, int(m.group(2) or 0)
        if m.group(3) == "p":
            h += 12
        return f"{h:02d}:{mins:02d}"
    if m := re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", t):
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    if m := re.search(r"\bat\s+(\d{1,2})\b(?!\s*(?:people|persons|of us|/|-))", t):
        h = int(m.group(1))
        if 1 <= h <= 12:  # "at 3" in office context means 3pm, "at 10" means 10am
            return f"{h + 12 if h < 8 else h:02d}:00"
    return None


def parse_duration_minutes(text: str) -> int | None:
    t = text.lower()
    if re.search(r"\bhalf an? hour\b", t):
        return 30
    if m := re.search(_NUM + r"\s*(minutes?|mins?|hours?|hrs?|h)\b", t):
        n = _to_number(m.group(1))
        return int(n * 60) if m.group(2).startswith("h") else int(n)
    return None


def parse_duration_days(text: str) -> int | None:
    t = text.lower()
    if m := re.search(_NUM + r"\s*(days?|weeks?|months?)\b", t):
        n = _to_number(m.group(1))
        unit = m.group(2)
        return int(n * (30 if unit.startswith("month") else 7 if unit.startswith("week") else 1))
    if re.search(r"\b(permanent(ly)?|indefinitely|forever)\b", t):
        return 9999
    return None


def parse_amount(text: str, answering: bool = False) -> float | None:
    """Dollar amounts. A bare number only counts when it answers "how much?"."""
    t = text.lower().replace("usd", "$")
    m = re.search(r"\$\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(k\b)?", t) or re.search(
        r"\b(\d[\d,]*(?:\.\d{1,2})?)\s*(k\b)?\s*(?:dollars|bucks|\$)", t
    )
    if not m and answering:
        m = re.search(r"(?<![\w./:-])(\d[\d,]*(?:\.\d{1,2})?)(\s*k\b)?(?![\w/:-])", t)
    if not m:
        return None
    value = float(m.group(1).replace(",", ""))
    return value * 1000 if m.group(2) else value


def parse_count(text: str, answering: bool = False) -> int | None:
    t = text.lower()
    nouns = r"(people|persons|attendees|participants|of us|guests|colleagues)"
    if m := re.search(_NUM + r"\s+" + nouns, t):
        return int(_to_number(m.group(1)))
    if answering and (m := re.fullmatch(r"\s*(\d+)\s*", t)):
        return int(m.group(1))
    return None


def parse_email(text: str) -> str | None:
    m = re.search(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", text)
    return m.group().lower() if m else None


def parse_ticket(text: str) -> str | None:
    if m := re.search(r"\b([A-Za-z]{2,5})-(\d{2,6})\b", text):
        return f"{m.group(1).upper()}-{m.group(2)}"
    if m := re.search(
        r"\b(?:ticket|incident|case|request)\s*(?:#|no\.?|number)?\s*(\d{3,6})\b",
        text,
        re.IGNORECASE,
    ):
        return f"INC-{m.group(1)}"
    return None


def match_enum(text: str, values: dict[str, list[str]]) -> str | None:
    """Exact alias match on word boundaries (longest first), then a typo-tolerant fallback."""
    t = " " + re.sub(r"[^a-z0-9+#.\s-]", " ", text.lower()) + " "
    aliases = sorted(
        ((a.lower(), canon) for canon, al in values.items() for a in [canon, *al]),
        key=lambda x: -len(x[0]),
    )
    for alias, canon in aliases:
        if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", t):
            return canon
    words = t.split()
    grams = words + [" ".join(p) for p in zip(words, words[1:], strict=False)]
    lookup = {a: c for a, c in aliases if len(a) >= 5}
    for g in grams:
        if len(g) >= 5 and (close := difflib.get_close_matches(g, lookup, n=1, cutoff=0.85)):
            return lookup[close[0]]
    return None


_PURPOSE_VERBS = (
    "build|run|debug|fix|investigate|analy[sz]e|check|review|prepare|create|update|test|"
    "support|query|pull|audit|migrate|deploy|monitor|process|reconcile|troubleshoot|train"
)
_JUSTIFICATION = re.compile(
    r"\b(?:because|since|so that|so i can|so we can|in order to|as i need to|"
    rf"to (?:{_PURPOSE_VERBS})|"
    r"i need it (?:to|for)|needed for|it's for|it is for|for (?:the|my|our) (?:\w+ )?"
    r"(?:project|audit|analysis|report|migration|investigation|release|launch))\b(.*)",
    re.IGNORECASE,
)


def parse_text(text: str, spec: SlotSpec) -> str | None:
    if spec.pattern:
        m = re.search(spec.pattern, text, re.IGNORECASE)
        return m.group(1).strip(" .") if m and m.group(1).strip(" .") else None
    if spec.name == "justification":
        m = _JUSTIFICATION.search(text)
        if m:
            return text[m.start() :].strip(" .") or None
        return None
    return text.strip() or None


def extract_slot(text: str, spec: SlotSpec, ref: date, answering: bool = False) -> object:
    kind = spec.type
    if kind == "date":
        return parse_date(text, ref)
    if kind == "time":
        return parse_time(text)
    if kind == "duration_minutes":
        return parse_duration_minutes(text)
    if kind == "duration_days":
        return parse_duration_days(text)
    if kind == "amount":
        return parse_amount(text, answering)
    if kind == "count":
        return parse_count(text, answering)
    if kind == "email":
        return parse_email(text)
    if kind == "ticket_id":
        return parse_ticket(text)
    if kind == "enum":
        return match_enum(text, spec.values or {})
    if kind == "text":
        return parse_text(text, spec)
    raise ValueError(f"unknown slot type: {kind}")


def extract_slots(
    text: str, intent: IntentSpec, ref: date, only: list[str] | None = None
) -> dict[str, object]:
    """Extract every slot of ``intent`` found in ``text``.

    ``only`` restricts extraction to the slots just asked for. In that case the
    text is an answer, so looser forms are accepted (a bare "200" is an amount).
    """
    out = {}
    for spec in intent.slots:
        if only is not None and spec.name not in only:
            continue
        value = extract_slot(text, spec, ref, answering=only is not None)
        if value is not None:
            out[spec.name] = value
    return out
