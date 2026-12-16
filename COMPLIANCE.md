# Compliance

> **Policy status:** the company AI, data-retention and acceptable-use policies are **placeholders** (`policies/*.md`, marked `PLACEHOLDER – pending company policy`). They are loaded through the `config.yaml → policies` hook. To activate a real policy, replace a file (or point the config key at a new file). No code change is needed. Optional YAML front matter in each file can set `blocked_terms` (output withheld) and `escalate_terms` (input sent to HITL). Until they are replaced, the UI and `/api/status` report that placeholders are in use.

## 1. Data flow

```mermaid
flowchart LR
  U[User browser] -->|HTTPS/localhost, X-API-Key| API[FastAPI<br/>auth · rate limit · CORS · size limit · CSP]
  API --> IG[Input guard<br/>NFKC · invisible-char strip · length<br/>injection heuristics · Presidio PII redaction]
  IG -->|redacted text only| UND[Intent understanding<br/>MiniLM embeddings + keyword cues]
  UND -->|unsure only, redacted, fenced as data| LLM[(Local Ollama<br/>127.0.0.1:11434)]
  UND --> FU[Follow-up policy<br/>defaults + stated assumptions<br/>≤1 combined question]
  FU --> H[Handlers<br/>side effects = mock + HITL]
  H --> OG[Output guard<br/>PII leak · unsafe · policy terms]
  OG --> API
  IG -.redacted.-> DB[(SQLite<br/>requests · reviews · labels<br/>outbox · audit hash chain)]
  OG -.-> DB
  DB --> REV[/review dashboard<br/>approve · edit · reject · label/]
```

Nothing leaves the machine: no cloud APIs, no telemetry (`HF_HUB_DISABLE_TELEMETRY=1`), and the LLM is local. The only outbound network use is the one-time model download (MiniLM from Hugging Face, the Ollama model through `ollama pull`), plus the Swagger UI assets that `/docs` loads in the browser from cdn.jsdelivr.net.

## 2. What is stored (SQLite `data/intent_router.db`)

| Table | Contents | Raw PII? |
|---|---|---|
| `requests` | id, timestamp, conversation id, user name (from the API key), **redacted** input, status, intents, confidence, route, response JSON, latency | No |
| `pending_clarifications` | **redacted** original text while waiting for the user's single reply | No |
| `reviews` | HITL queue: reasons, proposed response/actions (built from redacted text), decision, reviewer id, reason, label feedback | No |
| `labelled_examples` | Reviewer-confirmed or corrected intent labels with **redacted** text | No |
| `outbox` | Simulated side-effect actions executed after approval | No (placeholders only) |
| `audit_log` | Append-only hash chain (see §5) | No |

Never stored: raw input, API keys, LLM prompts. Application logs contain status lines only, never request text.

## 3. PII handling
- **Detection:** Microsoft Presidio pattern recognizers (email, phone, credit card with Luhn check, IBAN, IP, US SSN including any SSN-shaped value, bank and passport numbers, driver licence, UK NHS, crypto wallets). A regex fallback is used if Presidio fails to load.
- **Redaction happens first.** Every later stage (routing, LLM prompts, handlers, storage, audit) sees placeholders such as `<EMAIL_ADDRESS>`. A real email integration would resolve placeholders at send time from an encrypted vault (out of scope; see ASSUMPTIONS).
- **Known gap:** names, addresses and other free-text PII need spaCy NER (`pii.spacy_model: en_core_web_lg`), which is not installed by default because that model isn't on PyPI. Until it's enabled, a person's name such as "Raj" is stored as written.
- **Output guard:** every response and action payload is re-scanned. Leaked PII is redacted (flag `pii_leak:*`). Unsafe content, prompt or secret leaks and policy `blocked_terms` cause the response to be **withheld** and sent to HITL.
- **PII fishing:** requests for SSNs, card numbers, home addresses, "personal phone number of…" and similar are treated as injection and held for review.

## 4. Human-in-the-loop policy
A request goes to the review queue (status **needs approval**) when any of these is true:

| Trigger | Config flag |
|---|---|
| Suspected prompt injection or jailbreak (heuristic score ≥ `guard.injection_threshold`, or LLM Guard if enabled). **No handler runs.** | `hitl.escalate_on_injection` |
| Intent `risk_level: high` (complaint escalation), or the LLM rates the request high risk | `hitl.escalate_on_high_risk` |
| Any side effect (send email, create task, book meeting, create escalation): mocked, and only "executed" into `outbox` after approval | `hitl.escalate_on_side_effects` |
| Confidence < `routing.escalation_threshold` (a best-effort fallback answer is shown as provisional) | `hitl.escalate_on_low_confidence` |
| LLM offline or timed out **and** confidence < `routing.route_threshold` | same |
| Handler couldn't complete without the LLM (translation, open questions while offline) | always |
| Output guard withheld the response | always |
| Input contains a policy `escalate_terms` term | policy file |

Reviewers can **approve**, **edit** (the edited text replaces the response, then approve), or **reject** (a reason is required). They can also give the intent label a thumbs up or down and pick a corrected intent, which is saved to `labelled_examples` for improving the registry (`scripts/export_labels.py`). Every decision is written to the audit log with the reviewer id. The user's page polls and shows the outcome.

Every response shows a status: **answered**, **needs approval**, or **waiting for clarification**.

## 5. Audit log
- Fields: timestamp, request id, event, redacted input, detected intents, confidence, route, HITL decision, reviewer id, model and version (`embed:<model> | llm:<model>`, `app <ver>; registry <sha8>`), and details (status, reasons, PII types, injection score, user, conversation).
- **Append-only:** SQLite triggers abort any UPDATE or DELETE on `audit_log`.
- **Hash chain:** `hash_n = SHA-256(canonical_json(row_n) + hash_{n-1})`. `python scripts/verify_audit.py` (or `GET /api/audit/verify`, or the button on `/review`) recomputes the chain and reports the first bad row, whether it was modified, inserted or deleted. Tests show that tampering is detected even when an attacker drops the triggers.
- **Retention:** `retention.days` (default 30). `python scripts/purge.py [--dry-run]` deletes old rows from every table. For the audit log, the hash of the last purged row becomes the chain **anchor**, so the remaining chain still verifies, and a `retention_purge` event is appended. This is the only sanctioned deletion path.

## 6. Access control and transport security
- Roles: `user` (intake, own requests) and `reviewer` (also the queue, metrics, audit verification, policies). Keys are `name:key` pairs in `.env` (`USER_API_KEYS`, `REVIEWER_API_KEYS`), compared in constant time. `.env` is gitignored, `.env.example` holds placeholders only, and `scripts/init_env.py` generates random keys.
- Rate limits per key (`limits.rate_limit_per_minute`, `reviewer_rate_limit_per_minute`). Body limit `limits.max_body_bytes` (413, chunked uploads included). Text limit `limits.max_input_chars`.
- CORS allows `http://localhost:8000` and `http://127.0.0.1:8000` only. The server binds to 127.0.0.1.
- Headers: strict CSP (`default-src 'self'`, no inline script; relaxed only for `/docs`), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, COOP, `Cache-Control: no-store`.
- Frontend writes text with `textContent` only (no `innerHTML`), so there is no XSS from model or user text.

## 7. Model card

| | |
|---|---|
| **System** | Intent Router 1.0.0: hybrid intent classifier and router for workplace requests |
| **Components** | (a) `sentence-transformers/all-MiniLM-L6-v2` (Apache-2.0), nearest-example matching against `intents.yaml` plus typo-tolerant keyword cues; (b) optional local LLM through Ollama: default `qwen2.5:7b-instruct` (Apache-2.0), fast options `qwen2.5:1.5b-instruct` (Apache-2.0) or `phi4-mini` (MIT). Structured JSON output validated by Pydantic. |
| **Intended use** | Internal workplace assistant on a single machine: triage free-text requests, draft content, look up demo records, and queue risky actions for humans |
| **Out of scope** | Autonomous actions without review; legal, medical, HR or financial decisions; processing special-category data; multi-tenant or internet-facing deployment without further hardening |
| **Training data** | No training or fine-tuning. The registry examples (about 90) were written by hand. Reviewer labels are collected for future curation. |
| **Evaluation** | `eval/REPORT.md`. Offline (no LLM): 93.4% intent accuracy, 8.0% follow-up rate, 100% injection block or escalation on 28 adversarial items, plus a 33-case red-team test suite. Live LLM eval is pending Ollama install. |
| **Calibration** | Cosine similarity → logistic (`calibration_midpoint`, `calibration_k`), blended with LLM confidence (`semantic_weight`/`llm_weight` + `agreement_bonus`). Thresholds are in `config.yaml`. |

### Limitations and risks
- **English only.** Embeddings, keyword cues, date parsing and injection heuristics assume English. Other languages will mostly route to fallback or HITL.
- **Heuristic injection detection** can be evaded by novel phrasing. That's why side effects always need approval and the LLM never gets tool access. LLM Guard (`guard.llm_guard.enabled`) adds a model-based scanner at a large CPU cost.
- **Calibrated confidence is approximate.** Offline, the logistic mapping saturates near 1.0 for close matches; it's tuned on a small dataset.
- **LLM output** (summaries, drafts, answers) can be wrong or invented. The output guard checks safety, not factual accuracy. Answers carry a "general guidance only" note.
- **CPU-only latency:** a 7B model can take tens of seconds per call on this laptop. The hard timeout (`llm.timeout_s`) falls back to embedding routing plus HITL.
- **Single-process design:** rate limiting and the health thread are in memory. SQLite is not meant for high concurrency.
- **Demo data:** `data_lookup` reads a small fictional JSON file. No real systems are connected.
- **Name/address PII** is not redacted until spaCy NER is enabled (§3).
