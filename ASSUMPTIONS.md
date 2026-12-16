# Assumptions and Decisions

Decisions made without asking, so the build could keep going. Each one can be changed.

## Environment
- **Desktop location**: Windows 11 with a OneDrive-redirected Desktop, so the project lives in `C:\Users\shubh\OneDrive\Desktop\intent-router`. OneDrive will try to sync `.venv/` (~1–2 GB with torch) and `.cache/` (HF model). Consider pausing OneDrive sync for this folder.
- **Caches stay in the project**: `HF_HOME`, `SENTENCE_TRANSFORMERS_HOME` and `TLDEXTRACT_CACHE` point into `./.cache/` (gitignored). pip runs with `PIP_NO_CACHE_DIR=1`, so nothing is written outside the project folder.
- **Python 3.12.3** (meets the 3.11+ requirement).
- **"Latest December 2026 guidelines"** means: current stable versions of every package, checked on PyPI on 2026-12-15 and pinned exactly, plus current FastAPI/Pydantic v2 practice and the OWASP Top 10 for LLM Applications (prompt injection, sensitive info disclosure, excessive agency, etc.).

## Models
- **Default LLM**: `qwen2.5:7b-instruct` (Apache-2.0) via a local Ollama install. **Fast option**: `qwen2.5:1.5b-instruct` (Apache-2.0) or `phi4-mini` (MIT), set with `OLLAMA_MODEL` in `.env`. `qwen2.5:3b-instruct` was rejected because it uses the Qwen Research License, which is not OSI-approved.
- **Ollama install**: the user installs it with the official `OllamaSetup.exe`. The `irm … | iex` / `curl | sh` scripts were refused, as the brief requires.
- **Cloud models are not used**: they break the no-cloud rule, they don't support structured `format` output, and they need an account.
- **CPU-only target** (Iris Xe, 16 GB): the LLM is called only when the embedding signal is unsure. Output is capped (`num_predict`) and a hard timeout (`llm.timeout_s`) falls back to embedding-only routing plus HITL when confidence is low.
- **LLM offline**: the app still starts, shows an "LLM offline" banner, routes with embeddings only, sends low-confidence requests to HITL, and handlers use deterministic fallbacks (extractive summary, templated drafts). Translation and open-ended answers need the LLM, so offline they go to review.

## PII and guards
- **Presidio NER**: the spaCy model (`en_core_web_lg`) is distributed as a GitHub release, not on PyPI. The brief forbids downloading binaries outside well-known channels, so Presidio runs with its **pattern recognizers** (email, phone, credit card, IBAN, IP, US SSN, URL, etc.) on a blank spaCy pipeline. Person and location names are **not** detected by default. `pii.spacy_model` in `config.yaml` turns on NER once a model is installed.
- **Downstream text is redacted**: every stage after the input guard (routing, LLM prompts, handlers, storage, audit) sees only redacted text with placeholders such as `<EMAIL_ADDRESS>`. A mock email to `raj@acme.com` becomes a draft addressed to `<EMAIL_ADDRESS>`. A real integration would resolve placeholders at send time from an encrypted vault (out of scope).
- **LLM Guard** is behind `guard.llm_guard.enabled` (default `false`) because it pulls transformers plus DeBERTa weights, which is too heavy for the CPU target. It is listed in `requirements-optional.txt`. The heuristic injection rules are always on.
- **Injection is escalated, not executed**: suspected injection gets status `needs_approval`. No handler runs; the request waits in the review queue.

## Routing and follow-ups
- **Statuses**: `answered`, `needs_approval`, `needs_clarification` (shown as "waiting for clarification").
- **Low confidence never dead-ends**: when no intent reaches `escalation_threshold`, `general_fallback` writes a best-effort answer. The request also goes to HITL and the answer is shown as provisional.
- **Clarification is asked only when** confidence < `clarify_threshold` AND a required slot cannot be inferred or defaulted. One exception: a slot marked `ask_if_missing: true` in YAML (e.g. the text to summarize when none was given) is asked for whatever the confidence, because no sensible default exists. Each question is **one combined question** with suggested options.
- **At most one follow-up per conversation**: a reply to a clarification is re-run with clarifications disabled, so remaining gaps are filled with defaults and listed as assumptions.
- **"Draft" vs "send"**: drafting an email is answered directly. Words like "send", "email it to" or "mail it" add a mock `send_email` action, which needs HITL approval.
- **Dates**: relative dates ("tomorrow", "next Monday", "at 3pm") are resolved in the server's local timezone.
- **data_lookup** uses a small fictional demo dataset (`data/demo_records.json`: orders, tickets, inventory). No real systems are connected.

## Compliance
- **Retention vs. append-only audit**: the audit log is append-only (SQLite triggers block UPDATE/DELETE). Retention purge is the only sanctioned deletion. It removes rows older than `retention.days`, stores the last purged hash as an **anchor** so the remaining chain still verifies, and appends a `retention_purge` event.
- **Roles**: API keys in `.env` as `name:key` pairs (`USER_API_KEYS`, `REVIEWER_API_KEYS`). Reviewers can also use the user endpoints. The reviewer id recorded in the audit log is the `name` part.
- **Policies**: `policies/` holds placeholder files marked `PLACEHOLDER – pending company policy`. They are loaded through `config.yaml → policies` (path list plus optional YAML front-matter rules such as `blocked_terms`). Swapping in a real policy is a file or config change only, with no code change. The UI and `/api/status` report when placeholders are still in use.
- **/docs**: Swagger UI loads its JS/CSS from `cdn.jsdelivr.net` (FastAPI default). The CSP is relaxed for `/docs` only. Everything else is `default-src 'self'`.

## Evaluation
- The non-adversarial targets (≥ 90 % accuracy, ≤ 15 % follow-up rate) are measured now in **offline/embedding-only mode** with the real MiniLM model. The live LLM eval is the final step, listed under "Remaining after Ollama install".
- The eval dataset was written separately from the registry examples. Some overlap in phrasing is unavoidable, which is why the live and offline numbers are reported separately.

## Decisions made during the build
- **Keyword cues**: each intent has a YAML `keywords:` list. A hit (exact, or within one typo for words of 5+ letters) adds a capped bonus to the embedding score. This took offline accuracy from 83.2% to 93.4%. It is lexical and transparent, and new intents still need only YAML.
- **Lockfiles**: each lock is one single pip-compile resolution, so versions can't conflict: `requirements.lock` (core, used by Docker), `requirements-ci.lock` (core + dev, used by CI, resolution checked for Linux with `--require-hashes`), `requirements-all.lock` (core + ML + dev, the Windows dev machine). The Windows-generated full lock is not guaranteed on Linux (torch pulls platform-specific CUDA wheels there).
- **CI and Docker not executed**: the GitHub Actions workflow and the Dockerfile/compose are written but were not run. There is no GitHub remote, and building the images would pull container images, which the brief didn't ask for. The CI lock was checked for Linux with a pip dry-run.
- **Ruff unsafe fixes**: one auto-fix replaced `\u200b`-style escapes with literal invisible characters. These were reverted to escapes. Literal invisible characters in source are a "trojan source" risk.
- **Bandit B608**: three dynamic-SQL lines build identifiers from hard-coded lists only. They are documented as justified exceptions (`security/README.md`).
- **Statuses**: suspected injection maps to `needs_approval` (held, nothing executed), never a separate "blocked" status, so the UI keeps exactly three statuses.
- **Live eval**: run on 2026-12-16 after Ollama was installed (see below and `eval/REPORT.md`).

## Live-LLM decisions (2026-12-16, after Ollama was installed)
- **`llm.timeout_s` stays at 25 s.** The live eval with `qwen2.5:7b-instruct` (CPU only) timed all 110 LLM calls: classify p50 11.5 s, p95 21.0 s; generate p50 7.6 s, p95 19.9 s. Only 3 calls (2.7%) took longer than 25 s. Replaying the run with a 25 s cap leaves accuracy (96.4%) and follow-up rate (5.1%) unchanged, because a timed-out classification falls back to the embedding result and a timed-out generation goes to review. Raising the timeout would only rescue those 3 calls at the cost of longer worst-case waits; lowering it would start cutting off ordinary classify calls. Details: `eval/REPORT.md` → "Under the production 25 s timeout".
- **Known gap: the timeout is per call, not per request.** A compound request can make up to 3 LLM calls, so it can take longer than 25 s in total (worst case measured: 43 s). A per-request budget is a sensible follow-up; it isn't needed for correctness, because every slow path still ends in an answer or a review.
- **`llm.keep_alive: 30m`** (was hard-coded at 10 min). It keeps the model loaded through a demo or a quiet spell, since reloading a 7B model on CPU takes about 6 s plus a cold prompt cache.
- **Eval-only `--timeout` flag** on `eval/run_eval.py`, so the model can be measured without editing `config.yaml`.
- **Demo tooling**: `scripts/demo.ps1` / `demo_stop.ps1` (start and stop only the server they launched, tracked by PID file), `scripts/warmup.py` (one real classify call), `scripts/demo_tamper.py` (tampers with a throwaway *copy* of the database, never the live audit log) and `scripts/demo_dryrun.py` (end-to-end check of every DEMO.md scenario; excluded from unit-test coverage because it needs a running server). `demo.ps1 -Fresh` archives the old database to `data/archive/` instead of deleting it.
