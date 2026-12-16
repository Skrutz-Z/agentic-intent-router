# Licenses

Policy: only OSI-approved, free dependencies. No paid APIs, no cloud services and no telemetry. The gate is enforced by `scripts/check_licenses.py`, which runs in CI. Full transitive report: [`security/license-check.md`](security/license-check.md) (112 packages, **0 rejected**). Raw pip-licenses output: [`security/pip-licenses.md`](security/pip-licenses.md).

Project license: MIT.

## Direct runtime dependencies (`requirements.txt`, pinned; hashes in `requirements.lock`)

| Package | Version | License | Purpose |
|---|---|---|---|
| fastapi | 0.168.1 | MIT | API framework |
| uvicorn | 0.57.0 | BSD-3-Clause | ASGI server |
| pydantic | 2.14.4 | MIT | Validation, structured LLM output |
| PyYAML | 6.0.5 | MIT | Config and registry |
| httpx | 0.29.0 | BSD-3-Clause | Ollama HTTP client |
| python-dotenv | 1.2.4 | BSD-3-Clause | `.env` loading |
| presidio-analyzer | 2.2.366 | MIT | PII detection (Microsoft Presidio) |
| presidio-anonymizer | 2.2.366 | MIT | PII redaction |
| numpy | 2.4.6 | BSD-3-Clause | Vector math |

## ML (`requirements-ml.txt`; locked with everything else in `requirements-all.lock`; optional: the app falls back to a hashing embedder)

| Package | Version | License |
|---|---|---|
| sentence-transformers | 6.3.0 | Apache-2.0 |
| torch (transitive) | 2.15.0 | BSD-3-Clause / composite of OSI licenses |
| transformers (transitive) | 5.27.1 | Apache-2.0 |
| scipy (transitive) | 1.18.1 | BSD-3-Clause (Windows wheel bundles libgfortran under GPL-3.0 WITH GCC-exception-3.1, which is OSI-approved and allows linking) |

## Optional, off by default (`requirements-optional.txt`)

| Package | Version | License | Note |
|---|---|---|---|
| llm-guard | 0.3.16 | MIT | Behind `guard.llm_guard.enabled`. Not installed by default (heavy). |

## Dev / CI tooling (`requirements-dev.txt`)

| Package | Version | License |
|---|---|---|
| pytest | 9.2.0 | MIT |
| pytest-cov | 7.1.0 | MIT |
| ruff | 0.17.7 | MIT |
| pip-tools | 7.7.0 | BSD-3-Clause |
| pip-audit | 2.10.1 | Apache-2.0 |
| bandit | 1.9.4 | Apache-2.0 |
| detect-secrets | 1.5.0 | Apache-2.0 |
| pip-licenses | 6.0.2 | MIT |

## Models and runtimes (verified on each Hugging Face / GitHub page, 2026-12-15)

| Component | License | Source | Status |
|---|---|---|---|
| Ollama (runtime, installed by the user via `OllamaSetup.exe`) | MIT | github.com/ollama/ollama | ✅ used |
| `qwen2.5:7b-instruct` → Qwen/Qwen2.5-7B-Instruct | Apache-2.0 | HF model card | ✅ default |
| `qwen2.5:1.5b-instruct` → Qwen/Qwen2.5-1.5B-Instruct | Apache-2.0 | HF model card | ✅ fast option |
| `phi4-mini` → microsoft/Phi-4-mini-instruct | MIT | HF model card | ✅ fast option |
| `qwen2.5:3b-instruct` → Qwen/Qwen2.5-3B-Instruct | qwen-research (not OSI) | HF model card | ❌ **rejected** |
| sentence-transformers/all-MiniLM-L6-v2 | Apache-2.0 | HF model card | ✅ embeddings |
| spaCy `en_core_web_*` NER models | MIT | GitHub releases | ⚪ not installed (not on PyPI). Optional via `pii.spacy_model`. |

## Frontend
Plain HTML/CSS/JS written for this project, with no third-party frontend libraries. `/docs` (Swagger UI, Apache-2.0) is served by FastAPI from cdn.jsdelivr.net.
