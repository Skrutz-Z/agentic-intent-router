# Intent Router: Plan

## Goal
One input box. The system works out what the user wants (one or more intents), fills in the details it needs, routes the request to a handler and returns a useful answer, **using as few follow-up prompts as possible**. Compliance comes first: PII redaction, a hash-chained audit log, human-in-the-loop (HITL) review for risky or side-effecting work, and local-only models.

## Architecture

```
Browser (static HTML/JS) ──► FastAPI (auth, rate limit, CORS, size limit, security headers)
                                 │
                                 ▼
                          pipeline.Orchestrator
   1. guard.input_guard     normalize → length → injection score → PII redaction (Presidio)
   2. understanding
        segmenter            split instruction / payload / compound clauses
        semantic matcher     embeddings (MiniLM) vs. registry examples  ── fast path
        llm classifier       Ollama structured JSON (only when unsure)   ── slow path, timeout
        combiner             calibrated confidence
        slots                regex/date inference + YAML defaults + LLM slots
   3. registry               intents.yaml (YAML-only extensibility)
   4. followup policy        answer / assume+state / one combined clarifying question / HITL
   5. handlers/*             one module per intent; side effects are mocked + HITL
   6. guard.output_guard     PII leakage + unsafe content + policy terms
                                 │
              SQLite: requests, reviews, labelled_examples, audit_log (hash chain), outbox
```

How an LLM outage is handled: if Ollama is unreachable or times out, the pipeline uses the embedding matcher alone, sends low-confidence requests to HITL, and handlers fall back to deterministic methods (extractive summaries, templates).

## Milestones (one commit each)
1. Scaffold: git, venv, pinned deps, PLAN/ASSUMPTIONS, config + registry YAML, policies placeholders.
2. Input guard: normalization, injection heuristics (+ optional LLM Guard flag), Presidio PII redaction.
3. Intent understanding: embedder (MiniLM + hashing fallback), semantic matcher, Ollama client + mock, combiner, slot inference, segmenter.
4. Follow-up policy + handlers (11 intents incl. `general_fallback`) + output guard + orchestrator.
5. Storage, hash-chained audit, HITL queue, retention purge, verify script.
6. API + security (RBAC API keys, rate limit, CORS, headers, size limits) + intake UI + `/review` dashboard.
7. Tests (unit + integration + 25+ red-team), coverage ≥ 80 %, ruff.
8. Eval dataset (≥150) + run_eval.py + tuning loop + REPORT.md.
9. Security scans (pip-audit, bandit, detect-secrets, pip-licenses), lockfiles with hashes, LICENSES.md.
10. Docs (README, COMPLIANCE, model card), CI workflow, Dockerfile/compose, live smoke test (10 requests).
11. **Remaining after Ollama install:** live eval against `qwen2.5:7b-instruct`.

## Risks and mitigations
| Risk | Mitigation |
|---|---|
| CPU-only laptop, slow 7B model | Embedding-first; LLM only when unsure; `num_predict` cap; hard timeout → HITL |
| Ollama not installed yet | Mock LLM in tests; offline mode with banner; live eval deferred |
| Presidio NER needs a spaCy model from GitHub (not PyPI) | Use pattern recognizers on a blank spaCy pipeline; optional config to enable `en_core_web_lg` |
| LLM Guard heavy (transformers + model download) | Config flag, off by default; heuristics always on |
| Overfitting eval to registry examples | Registry examples written separately from the dataset; noted in REPORT |
| OneDrive syncing the large `.venv` / model cache | Documented; user can pause sync or mark it "free up space" |
| Cross-platform lockfile (Windows-generated) | CI installs core+dev locks only (no torch); Docker build validates Linux |
| Prompt injection via pasted payload | Heuristics scan the whole input including decoded base64; payload never treated as instructions in LLM prompts |
