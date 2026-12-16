"""Heuristic slot inference (dates, people, ids, languages...) so we can avoid asking."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from app.registry import IntentSpec

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_WD_ABBR = {w[:3]: i for i, w in enumerate(WEEKDAYS)} | {"tues": 1, "thur": 3, "thurs": 3}
LANGUAGES = [
    "english",
    "spanish",
    "french",
    "german",
    "italian",
    "portuguese",
    "dutch",
    "hindi",
    "bengali",
    "marathi",
    "tamil",
    "telugu",
    "urdu",
    "arabic",
    "chinese",
    "mandarin",
    "cantonese",
    "japanese",
    "korean",
    "russian",
    "polish",
    "turkish",
    "swedish",
    "norwegian",
    "danish",
    "finnish",
    "greek",
    "hebrew",
    "thai",
    "vietnamese",
    "indonesian",
    "malay",
    "ukrainian",
    "czech",
    "romanian",
    "hungarian",
    "punjabi",
    "gujarati",
    "kannada",
    "swahili",
]
_INFINITIVES = {
    "ask",
    "say",
    "tell",
    "let",
    "confirm",
    "request",
    "be",
    "do",
    "get",
    "make",
    "see",
    "check",
    "inform",
    "follow",
    "remind",
    "thank",
    "apologize",
    "explain",
    "discuss",
    "share",
    "update",
    "schedule",
    "invite",
    "send",
    "review",
}
_STOP_NAMES = {"me", "it", "this", "that", "them", "us", "the", "a", "an", "my", "our", "your", "about", "regarding", "on", "in", "for"}


# ---------------- dates ----------------


def parse_when(text: str, now: datetime) -> tuple[datetime, str] | None:
    """Very small relative date/time parser. Returns (datetime, matched label)."""
    t = text.lower()
    day: datetime | None = None
    label: list[str] = []
    if re.search(r"\bday after tomorrow\b", t):
        day, _ = now + timedelta(days=2), label.append("day after tomorrow")
    elif re.search(r"\b(tomorrow|tmrw|tmr|tomorow|2morrow)\b", t):
        day, _ = now + timedelta(days=1), label.append("tomorrow")
    elif re.search(r"\b(today|tonight|this (morning|afternoon|evening)|eod|end of (the )?day)\b", t):
        day, _ = now, label.append("today")
    elif m := re.search(r"\bin (\d+|a|an|one|two|three) (day|days|week|weeks|hour|hours)\b", t):
        n = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}.get(m.group(1)) or int(m.group(1))
        unit = m.group(2)
        delta = timedelta(hours=n) if unit.startswith("hour") else timedelta(days=n * (7 if unit.startswith("week") else 1))
        return now + delta, m.group(0)
    elif re.search(r"\bnext week\b", t):
        day = now + timedelta(days=(7 - now.weekday()))
        label.append("next week (Monday)")
    elif re.search(r"\bthis week\b", t):
        day = now + timedelta(days=1 if now.weekday() < 4 else 0)
        label.append("this week")
    else:
        m = re.search(
            r"\b(next |this |on |coming )?(monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|tues|wed|thu|thur|thurs|fri)\b", t
        )
        if m:
            target = _WD_ABBR[m.group(2)[:3]]
            ahead = (target - now.weekday()) % 7
            if ahead == 0 or (m.group(1) or "").strip() == "next":
                ahead = ahead or 7
            day = now + timedelta(days=ahead)
            label.append(m.group(0).strip())

    hour = minute = None
    if m := re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)\b", t):
        hour, minute = int(m.group(1)) % 12, int(m.group(2) or 0)
        if m.group(3).startswith("p"):
            hour += 12
        label.append(m.group(0))
    elif m := re.search(r"\bat (\d{1,2}):(\d{2})\b", t):
        hour, minute = int(m.group(1)), int(m.group(2))
        label.append(m.group(0))
    elif re.search(r"\bnoon\b", t):
        hour, minute = 12, 0
        label.append("noon")
    elif re.search(r"\bmorning\b", t):
        hour, minute = 9, 0
    elif re.search(r"\bafternoon\b", t):
        hour, minute = 14, 0
    elif re.search(r"\b(evening|tonight)\b", t):
        hour, minute = 18, 0
    elif re.search(r"\b(eod|end of (the )?day)\b", t):
        hour, minute = 17, 0

    if day is None and hour is None:
        return None
    if day is None:
        day = now if (hour, minute) > (now.hour, now.minute) else now + timedelta(days=1)
    if hour is None:
        hour, minute = 9, 0
    return day.replace(hour=hour, minute=minute or 0, second=0, microsecond=0), " ".join(label)


def fmt_when(dt: datetime) -> str:
    return dt.strftime("%a %d %b %Y, %H:%M")


# ---------------- slot extractors ----------------


def _clean_name(raw: str) -> str | None:
    words = raw.strip(" ,.?!").split()
    while words and words[-1].lower() in _STOP_NAMES:
        words.pop()
    if not words or words[0].lower() in _INFINITIVES or words[0].lower() in {"about", "regarding"}:
        return None
    name = " ".join(words)
    return name if name.lower() not in _STOP_NAMES else None


def extract_recipient(text: str) -> str | None:
    if "<EMAIL_ADDRESS>" in text:
        return "<EMAIL_ADDRESS>"
    pat = (
        r"\b(?:to|cc|email|e-mail|mail|message|ping|forward(?: it| this)? to|send(?: it| this)? to)\s+"
        r"((?:my |the |our |all )?(?!(?:me|it|this|that|them|to|about|for|an?|regarding|re)\b)[a-z][\w.\-']*"
        r"(?:\s+(?:team|manager|boss|lead|department|dept|group|panel|channel|vendor|client|customer|director|ops|squad))?)"
    )
    for m in re.finditer(pat, text, re.I):
        cand = _clean_name(m.group(1))
        if (
            cand
            and cand.lower() not in {"an", "a", "email", "mail", "e-mail", "message", "note", "reply"}
            and not re.match(r"^(?:my|the|our) (?:task|calendar|list|todo)", cand, re.I)
        ):
            if cand.lower().split()[0] in {"spanish", "french"} or cand.lower() in LANGUAGES:
                continue
            return cand
    return None


def extract_topic(text: str) -> str | None:
    m = re.search(
        r"\b(?:about|regarding|re:|on the subject of|concerning)\s+(.+?)(?=[.?!;,]|$|\s+(?:and|then|to)\s+(?:send|email|cc|schedule))", text, re.I
    )
    if m:
        return m.group(1).strip(" ,.")[:120] or None
    m = re.search(r"\basking (?:for|about)\s+(.+?)(?=[.?!;]|$)", text, re.I)
    return m.group(0).strip()[:120] if m else None


def extract_tone(text: str) -> str | None:
    t = text.lower()
    for word, tone in [
        ("formal", "formal"),
        ("friendly", "friendly"),
        ("casual", "casual"),
        ("polite", "polite"),
        ("apolog", "apologetic"),
        ("firm", "firm"),
        ("urgent", "urgent"),
        ("warm", "warm"),
    ]:
        if word in t:
            return tone
    return None


def extract_task_title(text: str) -> str | None:
    q = re.search(r"[\"“']([^\"”']{3,})[\"”']", text)
    if q:
        return q.group(1).strip()
    m = re.search(
        r"\b(?:remind me to|reminder to|remember to|task to|todo to|to-do to|forget to|ticket to|note down|"
        r"add (?:a )?(?:task|todo|to-do|reminder)(?: to| for)?|create (?:a )?(?:task|todo|to-do|ticket)(?: to| for)?|"
        r"make (?:a )?(?:task|ticket|todo)(?: to| for)?|set (?:a )?reminder(?: to| for)?|log (?:a )?task(?: to)?|add to my list|remember to|remi?nd me (?:to|2))\s*[:\-]?\s+(.+)",
        text,
        re.I,
    )
    if not m:
        return None
    title = m.group(1)
    title = re.split(
        r"\s+(?:by|on|at|before|due|tomorrow|tmrw|tmr|tomorow|2morrow|today|tonight|next|this|in \d+|every)\b|[,.;!?]", title, maxsplit=1, flags=re.I
    )[0]
    title = title.strip(" ,.")
    return title or None


def extract_priority(text: str) -> str | None:
    t = text.lower()
    if re.search(r"\b(urgent|asap|high priority|critical|p1|immediately|right away)\b", t):
        return "high"
    if re.search(r"\b(low priority|whenever|no rush|p3)\b", t):
        return "low"
    return None


def extract_record(text: str) -> tuple[str, str] | None:
    """Return (record_id, record_type)."""
    if m := re.search(r"\b(TCK-\d+)\b", text, re.I):
        return m.group(1).upper(), "ticket"
    if m := re.search(r"\bticket\s*(?:no\.?|number|#)?\s*#?\s*(\d{2,})\b", text, re.I):
        return f"TCK-{m.group(1)}", "ticket"
    if m := re.search(r"\b([A-Z]{2,4}-\d{2,4})\b", text, re.I):
        return m.group(1).upper(), "inventory"
    if m := re.search(r"\b(?:order|ord|shipment|package|po)\s*(?:no\.?|number|#)?\s*#?\s*(\d{4,})\b", text, re.I):
        return m.group(1), "order"
    if m := re.search(r"#\s?(\d{4,})\b", text):
        return m.group(1), "order"
    if m := re.search(r"(?<![\d:$€£.,])\b(\d{5,})\b(?![\d:])", text):
        return m.group(1), "order"
    return None


def extract_language(text: str) -> str | None:
    t = text.lower()
    m = re.search(r"\b(?:to|into|in)\s+(" + "|".join(LANGUAGES) + r")\b", t)
    if m:
        return m.group(1).capitalize()
    m = re.search(r"\b(" + "|".join(LANGUAGES) + r")\b", t)
    if m and re.search(r"\b(translat|say|mean|language)", t):
        return m.group(1).capitalize()
    return None


def extract_translation_text(text: str) -> str | None:
    q = re.search(r"[\"“']([^\"”']{2,})[\"”']", text)
    if q:
        return q.group(1)
    m = re.search(r"\b(?:how (?:do|would) (?:you|i) say|translate|say)\s+(.+?)\s+(?:in|into|to)\s+[a-z]+\s*\??$", text, re.I)
    if m and m.group(1).lower() not in {"this", "that", "it", "the following", "this message", "this paragraph", "this email", "the above"}:
        return m.group(1).strip()
    return None


def extract_attendees(text: str) -> str | None:
    m = re.search(
        r"\bwith\s+((?:my |the |our )?[a-z][\w\-']*(?:\s+(?:team|manager|boss|lead|client|clients|department|dept|group|panel|folks|vendor))?"
        r"(?:\s*(?:,|and|&)\s*(?:my |the )?[a-z][\w\-']*)*)",
        text,
        re.I,
    )
    if m:
        cand = re.split(r"\s+(?:tomorrow|today|next|this|on|at|for|about|in|from|regarding|to)\b", m.group(1), maxsplit=1, flags=re.I)[0]
        cand = _clean_name(cand)
        if cand:
            return cand
    t = text.lower()
    if re.search(r"\b(standup|stand-up|team meeting|all-hands|all hands)\b", t):
        return "the team"
    if re.search(r"\b(move|reschedule|push|shift)\b", t):
        return "existing attendees"
    return None


def extract_duration(text: str) -> str | None:
    t = text.lower()
    if m := re.search(r"\b(\d+)\s*-?\s*(min|mins|minute|minutes|m)\b", t):
        return f"{m.group(1)} minutes"
    if m := re.search(r"\b(\d+(?:\.\d+)?|an|one|two)\s*-?\s*(hour|hours|hr|hrs|h)\b", t):
        n = {"an": "1", "one": "1", "two": "2"}.get(m.group(1), m.group(1))
        return f"{n} hour" + ("" if n == "1" else "s")
    if "half an hour" in t or "half hour" in t:
        return "30 minutes"
    if re.search(r"\b(quick|brief|short)\b", t):
        return "15 minutes"
    return None


def extract_meeting_topic(text: str) -> str | None:
    topic = extract_topic(text)
    if topic:
        return topic
    m = re.search(
        r"\b(kickoff|kick-off|1:1|one-on-one|sync|standup|stand-up|review|retro|retrospective|planning|demo|interview|catch up|catch-up)\b",
        text,
        re.I,
    )
    return m.group(1).lower() if m else None


def extract_summary_length(text: str) -> str | None:
    t = text.lower()
    if re.search(r"\b(one|1) (sentence|line)\b|\btl;?dr\b|\btldr\b", t):
        return "1 sentence"
    if m := re.search(r"\b(\d+|three|five|two|four) (bullet|bullets|points|bullet points)\b", t):
        n = {"two": "2", "three": "3", "four": "4", "five": "5"}.get(m.group(1), m.group(1))
        return f"{n} bullet points"
    if "paragraph" in t:
        return "1 paragraph"
    if "bullet" in t:
        return "3 bullet points"
    return None


def extract_fields(text: str) -> str | None:
    t = text.lower()
    found = [
        f
        for f in ["action items", "dates", "deadlines", "amounts", "names", "emails", "phone numbers", "decisions", "contact details", "figures"]
        if f.rstrip("s") in t
    ]
    if "dollar" in t or "money" in t or "cost" in t:
        found.append("amounts")
    return ", ".join(dict.fromkeys(found)) or None


def _has_question(text: str) -> bool:
    return len(text.split()) >= 2


def extract_slots(spec: IntentSpec, clause: str, payload: str | None, full_text: str, now: datetime) -> dict[str, Any]:
    """Infer as many slots as possible for `spec` from the clause, payload and full text."""
    found: dict[str, Any] = {}
    scope = f"{clause} {payload or ''}".strip()
    for slot in spec.slots:
        value: Any = None
        if slot == "text":
            if payload:
                value = payload
            elif spec.name == "translate_text":
                value = extract_translation_text(clause)
            elif spec.name in ("summarize_text", "extract_info"):
                m = re.search(r":\s*(.{40,})$", clause)
                value = m.group(1) if m else (clause if len(clause.split()) >= 40 else None)
        elif slot == "question":
            value = clause if _has_question(clause) else None
        elif slot == "recipient":
            value = extract_recipient(clause) or extract_recipient(full_text)
        elif slot == "topic" and spec.name == "schedule_meeting":
            value = extract_meeting_topic(clause)
        elif slot == "topic":
            value = extract_topic(clause)
        elif slot == "tone":
            value = extract_tone(full_text)
        elif slot == "title":
            value = extract_task_title(clause) or extract_task_title(full_text) or ((payload or "").split("\n")[0][:120] or None)
        elif slot in ("due", "when"):
            parsed = parse_when(clause, now) or parse_when(full_text, now)
            value = f"{fmt_when(parsed[0])} ({parsed[1]})" if parsed and parsed[1] else (fmt_when(parsed[0]) if parsed else None)
        elif slot == "priority":
            value = extract_priority(full_text)
        elif slot in ("record_id", "order_ref"):
            rec = extract_record(scope) or extract_record(full_text)
            value = rec[0] if rec else None
            if rec and "record_type" in spec.slots:
                found["record_type"] = rec[1]
        elif slot == "record_type":
            continue
        elif slot == "target_language":
            value = extract_language(clause) or extract_language(full_text)
        elif slot == "issue":
            value = clause if len(clause.split()) >= 1 else None
        elif slot == "attendees":
            value = extract_attendees(clause) or extract_attendees(full_text)
        elif slot == "duration":
            value = extract_duration(clause)
        elif slot == "length":
            value = extract_summary_length(full_text)
        elif slot == "fields":
            value = extract_fields(clause)
        if value not in (None, ""):
            found[slot] = value
    return found
