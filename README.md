# Intent Router

Type anything into one box. Intent Router works out what you want (one intent or several), fills in the details it needs, sends the request to the right handler and returns a useful answer, **asking as few follow-up questions as possible**. It runs entirely locally: Ollama for the LLM, MiniLM for embeddings, Presidio for PII, SQLite for storage. Risky or side-effecting work goes to a human reviewer, and everything is recorded in a tamper-evident audit log.

| | |
|---|---|
| Intake UI | http://localhost:8000 |
| HITL review dashboard | http://localhost:8000/review |
| API docs (OpenAPI) | http://localhost:8000/docs |

## Setup (Windows PowerShell, 4 commands)

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install --require-hashes -r requirements-all.lock
.\.venv\Scripts\python scripts\init_env.py          # creates .env with random user + reviewer API keys (printed once)
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On macOS/Linux use `.venv/bin/python`. `requirements-all.lock` was generated on Windows. On Linux, install `requirements-ci.lock` (core + dev, verified with `--require-hashes`), then `pip install -r requirements-ml.txt`.

**LLM (optional, recommended):** install Ollama with the official installer from https://ollama.com/download, then run `ollama pull qwen2.5:7b-instruct`. For a faster CPU option, set `OLLAMA_MODEL=qwen2.5:1.5b-instruct` (or `phi4-mini`) in `.env`. Without Ollama the app still runs: it shows an **"LLM offline"** banner, routes with embeddings only, and sends low-confidence requests to review.

The first start downloads `all-MiniLM-L6-v2` (~90 MB) into `./.cache/hf`. Every cache stays inside the project folder.

## Architecture

```mermaid
flowchart TD
  A[POST /api/route<br/>X-API-Key · rate limit · body limit · CORS · CSP] --> G1
  subgraph Pipeline
    G1[1 · Input guard<br/>normalize · length · injection heuristics<br/>Presidio PII redaction] -->|injection| HITL
    G1 --> S[Segmenter<br/>instruction / payload / clauses]
    S --> E[2a · Semantic match<br/>MiniLM + YAML keyword cues]
    E -->|confident| C[Combiner<br/>calibrated confidence]
    E -->|unsure only| L[2b · LLM classifier<br/>Ollama · JSON schema · Pydantic<br/>num_predict cap · hard timeout]
    L -->|timeout/offline → fallback| C
    C --> F[4 · Follow-up policy<br/>infer → default + state assumption<br/>→ ONE combined question only if needed]
    F -->|missing + unsure| Q[needs_clarification]
    F --> H[5 · Handlers, one per intent<br/>compound requests pass context]
    H --> O[6 · Output guard<br/>PII leak · unsafe · policy terms]
  end
  R[(3 · intents.yaml<br/>registry)] -.-> E & L & F & H
  O -->|side effects · high risk · low conf · withheld| HITL[needs_approval → /review<br/>approve · edit · reject · label]
  O --> ANS[answered]
  HITL --> AUD[(SQLite<br/>hash-chained audit log)]
  ANS --> AUD
  Q --> AUD
```

| Module | Stage |
|---|---|
| `app/guard/input_guard.py`, `injection.py`, `pii.py` | 1. Input guard |
| `app/understanding/segmenter.py`, `semantic.py`, `llm.py`, `classifier.py`, `slots.py` | 2. Intent understanding |
| `app/registry/intents.yaml` | 3. Intent registry |
| `app/followup.py` | 4. Follow-up minimization |
| `app/handlers/*.py` | 5. Handlers (11 intents including `general_fallback`; side effects are mocked) |
| `app/guard/output_guard.py` | 6. Output guard |
| `app/pipeline.py` | Orchestrator |
| `app/hitl.py`, `app/audit.py`, `app/storage.py` | HITL queue, hash chain, SQLite |
| `app/security.py`, `app/main.py` | RBAC, rate limit, headers, API |
| `app/static/` | Intake and review UIs (vanilla JS, no build step) |

### How follow-ups are kept low
1. **Infer** slots from the text: dates ("next Tuesday 2pm"), people ("with Priya"), ids (`TCK-881`, `#55012`), languages, durations, recipients, pasted payloads.
2. **Default and say so:** a missing optional detail gets its YAML default, and the reply lists the assumption ("Length: assumed 30 minutes").
3. **Compound requests in one pass:** "summarize this and email it to Raj" runs both handlers, and the email body is the summary.
4. **Ask only when needed:** only if confidence < `clarify_threshold` **and** a required slot can't be inferred, or the slot has no possible default (e.g. the text to summarize). Then **one** combined question with clickable suggestions.
5. **Never twice:** the reply to a clarification is processed with questions disabled. Remaining gaps become "TBD" and are listed.
6. The follow-up rate is tracked live (`/api/metrics`, `/review`) and in the eval.

## Adding an intent (YAML only)

Add an entry to `app/registry/intents.yaml` and restart:

```yaml
  - name: book_room
    description: Reserve a conference room.
    risk_level: medium
    side_effects: true          # → HITL approval before the (mock) booking
    handler: generic            # LLM-backed generic handler; no code needed
    examples: ["book a conference room for 3pm", "reserve meeting room 4B tomorrow"]
    keywords: ["conference room", "meeting room", reserve]
    slots:
      room: {required: true, default: null, description: which room, suggestions: ["4B", "Atlas"]}
      when: {required: false, default: "next available slot", description: date and time}
```

The registry is validated at startup: unique names, exactly one fallback, examples required, handler must exist. Write a dedicated module in `app/handlers/` only if you need custom logic. `tests/test_compliance.py::test_new_intent_via_yaml_only` proves this path works.

## Using it

**Intake page** (`/`), described:
- A header with links to Review and API docs.
- A yellow **LLM offline** banner when Ollama is unreachable, and a blue note when the policies are still placeholders.
- A password field for your API key and a large text box with **Send** (Ctrl+Enter).
- Each response is a card with a coloured status pill (**Answered** in green, **Needs approval** in amber, **Waiting for clarification** in blue), the detected intents with confidence, the route and the latency.
- The card body has the answer, "Assumptions made instead of asking", and any PII-redaction or review-reason notes.
- Clarification cards show suggestion chips that append to your reply.
- Cards that need approval update themselves once a reviewer decides.

**Review dashboard** (`/review`), described:
- A reviewer-key field, a status filter (pending / approved / edited / rejected / all), and a **Verify audit chain** button that shows ✔/✖.
- Metric tiles: follow-up rate, escalation rate, pending reviews, requests, p50/p95 latency.
- One card per item: red reason tags, the redacted input, the proposed response, simulated actions as JSON, an editable response box and a reason field.
- **Approve**, **Save edit & approve** and **Reject** (reason required) buttons, plus 👍/👎 and a corrected-intent dropdown that save labelled data.

**API:** `POST /api/route {"text": "...", "conversation_id": "optional"}` with the `X-API-Key` header. Full schema at `/docs`.

## Configuration
- `config.yaml`: every threshold (routing, clarify, escalation, LLM-skip, keyword boost), limits, LLM timeout and token caps, HITL triggers, retention and policy files.
- `.env`: API keys (`name:key` pairs), `OLLAMA_BASE_URL`, `OLLAMA_MODEL`. See `.env.example`.
- `policies/`: placeholder policy docs loaded through a config hook. See COMPLIANCE.md.

## Quality and security checks

```powershell
.\.venv\Scripts\python -m pytest --cov                     # 147 tests, ~97% coverage, LLM mocked
.\.venv\Scripts\ruff check . ; .\.venv\Scripts\ruff format --check .
.\.venv\Scripts\pip-audit --cache-dir .cache\pip-audit
.\.venv\Scripts\bandit -r app scripts eval
.\.venv\Scripts\detect-secrets scan --exclude-files "\.venv|\.cache|\.git/"
.\.venv\Scripts\pip-licenses --format=json --from=mixed | .\.venv\Scripts\python scripts\check_licenses.py
.\.venv\Scripts\python eval\run_eval.py --llm off           # or --llm ollama once Ollama is installed
```

Reports are in `security/` and `eval/`. CI (`.github/workflows/ci.yml`) runs lint, tests, pip-audit, bandit, detect-secrets and the license gate.

## Compliance scripts
- `python scripts/verify_audit.py`: verify the audit hash chain (exit code 1 if it has been tampered with).
- `python scripts/purge.py --dry-run` / `python scripts/purge.py`: retention purge (`retention.days`).
- `python scripts/export_labels.py`: export reviewer-labelled examples as YAML suggestions for the registry.

## Docker (optional)
```powershell
python scripts\init_env.py
docker compose up -d --build
docker compose exec ollama ollama pull qwen2.5:7b-instruct
```
Both containers bind to 127.0.0.1. The Dockerfile has not been built on this machine (see the final report).

## Remaining after Ollama install
The live eval against the real model is the last step. It needs Ollama, installed with the official OllamaSetup.exe from https://ollama.com/download.
```powershell
ollama pull qwen2.5:7b-instruct
# optional: raise llm.timeout_s to 60 in config.yaml so the eval measures the model, not the timeout
.\.venv\Scripts\python eval\run_eval.py --llm ollama -v --json eval\results_live.json
```
If it's too slow on CPU, set `OLLAMA_MODEL=qwen2.5:1.5b-instruct` (Apache-2.0) or `phi4-mini` (MIT) in `.env`, run `ollama pull <model>`, and re-run. Then copy the results into `eval/REPORT.md`.

## Docs
[PLAN.md](PLAN.md) · [ASSUMPTIONS.md](ASSUMPTIONS.md) · [COMPLIANCE.md](COMPLIANCE.md) (data flow, PII, HITL, model card) · [LICENSES.md](LICENSES.md) · [eval/REPORT.md](eval/REPORT.md) · [security/README.md](security/README.md)
