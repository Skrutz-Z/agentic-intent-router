# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-16

### Added
- Router agent loop: guardrails, intent classification, slot extraction, one combined follow-up question, policy check, approval queue and tool execution.
- TF-IDF + logistic regression intent classifier with slot-evidence reranking, plus an optional Ollama LLM classifier.
- Slot extractors for dates, times, durations, amounts, counts, emails, ticket IDs, catalogue values and justifications.
- YAML policy engine, SQLite approval queue with separation of duties, and a hash-chained, PII-redacted audit log.
- CLI (`chat`, `route`, `eval`, `serve`) and a FastAPI service.
- Demo configuration for a fictional workplace assistant with 7 intents and 8 policy rules.
- 114-case multi-turn evaluation, threshold tuning by cross-validation, 66 tests, and CI with an accuracy gate.
