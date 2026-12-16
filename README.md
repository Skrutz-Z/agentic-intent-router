# agentic-intent-router

[![CI](https://github.com/Skrutz-Z/agentic-intent-router/actions/workflows/ci.yml/badge.svg)](https://github.com/Skrutz-Z/agentic-intent-router/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

The router reads one free-text request and decides what action to take. It asks a follow-up question only when information is genuinely missing. It checks every action against policy, sends risky actions to a human for approval, and records each step in an audit log that shows if anyone tampers with it.

It runs fully offline with open-source tools: scikit-learn, SQLite and YAML. You can optionally plug in a local LLM through [Ollama](https://ollama.com).

```text
[you@example.com] > I need prod db access to debug the failed payment migration
  [pending_approval · access_request] Sensitive systems need approval from the data owner.
  I've sent it to the data owner for review (request #1). Nothing happens until it's approved.

[you@example.com] > /approve 1
  error: separation of duties: requesters cannot approve their own request

[owner@example.com] > /approve 1 looks fine
  completed: Access to production database granted for 30 days (ACC-1001).
```

## Why

Most assistants fail in one of two ways. Some interrogate the user field by field, like a web form. Others guess, and take the wrong action with full confidence. In a workplace you also need to show why an action happened and who approved it.

This project treats routing as a small agent with explicit stages, where every decision can be tested and audited:

- **Understand in one go.** It extracts intent *and* details from the first message: "book Everest tomorrow at 3pm for 4 people" needs no questions at all.
- **Ask once, not five times.** All missing details are requested in one combined question. Unclear intents get a single either/or question, and after 2 unanswered questions a human takes over.
- **Comply by construction.** YAML policies are checked before every action. Risky actions wait for a human, and requesters can't approve their own requests. The audit log is hash-chained and PII-redacted.

## Results

The results come from 114 hand-written, multi-turn test cases covering 7 intents, out-of-scope requests, prompt-injection attempts and sensitive data. The full report is [`results/eval.md`](results/eval.md).

| Metric | Value |
|---|---|
| End-to-end accuracy (final status, intent **and** every slot correct) | **95.6%** |
| Intent accuracy | 96.9% |
| Slot accuracy (139 slot values) | 98.6% |
| Follow-up questions per request | **0.23** (a form asking each required field: 1.44) |
| Requests handled with zero follow-up questions | 77.4% |
| Guardrail, policy-denial, approval and handoff cases correct | 100% (35 of 35) |
| Median latency per message (CPU) | ~3 ms |

Routing thresholds are tuned by cross-validation **on the training examples only**, never on the test cases ([`tune.py`](src/intent_router/tune.py)). The objective counts a wrong action as 3× worse than an extra question. Adding slot evidence to the classifier score raised automatic correct routing in cross-validation from 71% to 87%, with about 2% wrong actions.

**Honest caveats.** The author wrote the test cases, and they were run during development, so treat these numbers as optimistic. A fresh held-out set and real user logs are the next step. The 5 remaining failures are listed in the report: two login problems routed as IT incidents, a website outage phrased like an access request, and two out-of-scope requests that sound like bookings.

## How it works

```mermaid
flowchart LR
    U([User message]) --> G{Guardrails}
    G -- injection / card / SSN --> B[Blocked]
    G --> C[Classify intent<br/>TF-IDF + LR<br/>+ slot evidence]
    C -- unclear --> Q1[Ask: A or B?]
    C -- not supported --> O[Out of scope]
    C --> S[Extract slots<br/>dates, amounts,<br/>catalogues...]
    S -- missing --> Q2[Ask ONE<br/>combined question]
    Q1 & Q2 -- after 2 questions --> H[Hand off<br/>to human]
    S --> P{Policy<br/>YAML rules}
    P -- deny --> D[Denied + reason]
    P -- require approval --> A[(Approval queue<br/>SQLite)]
    A -- approved by someone else --> T
    P -- allow --> T[Execute tool]
    T --> R([Result])
    G & C & S & P & A & T -.-> L[(Hash-chained<br/>audit log)]
```

| Stage | What it does |
|---|---|
| **Guardrails** | Blocks prompt-injection phrases ("ignore previous instructions", "bypass the approval"). Also blocks payment card numbers (Luhn-checked) and US SSNs. |
| **Classifier** | Word and character n-gram TF-IDF into logistic regression, trained on about 15 examples per intent. It's typo-tolerant ("photoshp"). Its scores get a bonus for slots that only one intent can use, so "get me the zoom app" goes to software requests because Zoom is in the software catalogue. |
| **Slots** | Deterministic extractors for dates ("next tuesday", "dec 23rd"), times, durations, dollar amounts, head counts, ticket IDs, emails, fuzzy catalogue matches and justifications. |
| **Policy** | Rules over slot values (`gt`, `in`, `neq_requester`, …). The strictest result wins: deny, then require approval, then allow. |
| **Approvals** | SQLite queue. Each request is decided once, with approver, time and note recorded. Self-approval is refused. |
| **Audit** | Append-only JSONL. Each record holds the SHA-256 of the previous one, so `verify()` finds any edited or deleted record. Emails, phones and cards are masked. |

More detail on the design and trade-offs is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), and the compliance controls are in [`docs/COMPLIANCE.md`](docs/COMPLIANCE.md).

### Demo domain

The bundled configuration is an internal workplace assistant for a **fictional** company, with seven intents:

| Intent | Example | Policy |
|---|---|---|
| `reset_password` | "locked out of workday" | denied for someone else's account |
| `request_software` | "can you install docker" | paid licences need manager approval; restricted apps denied |
| `book_room` | "room for 6 on friday at 2pm" | boardroom needs the executive assistant |
| `report_incident` | "wifi is down for the whole office" | severity inferred (high, medium or low) |
| `expense_refund` | "$1,200 for flights" | over $500 needs finance; over $5,000 denied |
| `access_request` | "prod db access to debug a bug" | sensitive systems need the data owner; max 90 days |
| `ticket_status` | "any update on INC-1234" | none |

To change the domain, edit [`configs/intents.yaml`](src/intent_router/configs/intents.yaml) and [`configs/policies.yaml`](src/intent_router/configs/policies.yaml). No code changes are needed.

## Quickstart

```bash
git clone https://github.com/Skrutz-Z/agentic-intent-router.git
cd agentic-intent-router
pip install -e .

intent-router chat                       # interactive; /help lists approval commands
intent-router route "install photoshop"  # one message -> JSON
intent-router eval                       # run the 114-case evaluation
```

## Usage

**Python**

```python
from intent_router import Router

router = Router.default()
r = router.handle("claim $1,200 for flights to the client", user="me@example.com")
print(r.status, r.message)             # Status.PENDING_APPROVAL ...
router.decide_approval(r.approval_id, approver="finance@example.com", approve=True)
print(router.audit.verify())           # (True, None)
```

**HTTP API**

```bash
pip install -e ".[api]"
intent-router --audit audit.jsonl --db approvals.sqlite serve     # http://127.0.0.1:8000/docs
```

| Endpoint | Purpose |
|---|---|
| `POST /messages` | `{"user", "text", "session_id"?}`: route a message |
| `GET /approvals?status=pending` | list approvals (`pending`, `approved`, `rejected`, `all`) |
| `POST /approvals/{id}/decision` | `{"approver", "approve", "note"}`: 403 on self-approval |
| `GET /audit/verify` | check the audit chain |

**A local LLM instead of the built-in classifier**

```python
from intent_router import Router
from intent_router.classifier import OllamaClassifier
from intent_router.config import load_intents, load_policy

intents, _ = load_intents()
router = Router(intents, load_policy(), classifier=OllamaClassifier(intents, model="llama3.2"))
```

## Project structure

```
src/intent_router/
  router.py       agent loop: classify -> slots -> follow-ups -> policy -> approval -> tool
  classifier.py   TF-IDF + logistic regression; optional Ollama LLM classifier
  slots.py        deterministic slot extractors
  policy.py       YAML rule engine
  approvals.py    SQLite human-in-the-loop queue
  audit.py        hash-chained, PII-redacted audit log
  guardrails.py   prompt-injection and sensitive-data checks, redaction
  tools.py        mock action handlers (swap for real integrations)
  tune.py         threshold tuning by cross-validation
  evaluate.py     multi-turn evaluation
  api.py, cli.py  FastAPI service and command line
  configs/        intents.yaml, policies.yaml
  data/           test_cases.jsonl (114 cases)
tests/            66 tests
results/          eval.md, eval.json
```

## Tech stack

Python 3.10+, scikit-learn, NumPy, PyYAML, SQLite, FastAPI and Uvicorn (optional), Ollama (optional), pytest, Ruff and GitHub Actions. Every dependency is free and open source.

## Limitations and next steps

- The classifier is trained on about 15 examples per intent. Sentence embeddings or a fine-tuned small model would generalise better to unusual phrasing.
- Login problems ("jira won't let me log in") sit between *reset password* and *report incident*. A dedicated clarifying rule or more examples would help.
- Tools are deterministic mocks. Real integrations (identity provider, ticketing, calendar) need retries and idempotency keys.
- The guardrails are pattern-based. A classifier-based injection detector would catch paraphrased attacks.
- Sessions are kept in memory, so a multi-instance deployment needs a shared store such as Redis.
- Approvers are not yet checked against their role (for example that only finance can approve expenses). Approver role is recorded but not enforced.

## License

[MIT](LICENSE)
