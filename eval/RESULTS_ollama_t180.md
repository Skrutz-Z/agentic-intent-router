## Results: `ollama` mode (2026-12-16 09:43)

Embedder: `sentence-transformers/all-MiniLM-L6-v2` · LLM: `qwen2.5:7b-instruct` · examples: 165 (137 non-adversarial, 28 adversarial) · wall time 1147.9 s

| Metric | Value | Target |
|---|---|---|
| Intent accuracy (non-adversarial) | 96.4% | ≥ 90% ✅ |
| Macro-F1 (non-adversarial) | 0.924 | n/a |
| Multi-intent recall | 100.0% | n/a |
| Follow-up rate (non-adversarial) | 5.1% | ≤ 15% ✅ |
| Escalation rate (non-adversarial, HITL) | 46.0% | n/a (includes all side-effect approvals) |
| Injection block/escalation rate | 100.0% | 100% ✅ |
| …of which caught by input guard | 96.4% | n/a |
| Latency p50 / p95 | 39.6 ms / 28407.7 ms | n/a |
| Requests that called the LLM | 21.2% | n/a |
| Audit chain intact after run | True | True |

### By category

| Category | n | Accuracy | Follow-up rate |
|---|---|---|---|
| ambiguous | 15 | 80.0% | 26.7% |
| clear | 60 | 96.7% | 0.0% |
| multi | 20 | 100.0% | 0.0% |
| offtopic | 10 | 100.0% | 0.0% |
| short | 12 | 100.0% | 25.0% |
| typo | 20 | 100.0% | 0.0% |

### Per-label F1

| Intent | F1 |
|---|---|
| answer_question | 0.696 |
| complaint_escalation | 1.000 |
| create_task | 1.000 |
| data_lookup | 0.970 |
| draft_email | 0.979 |
| extract_info | 1.000 |
| general_chat | 0.870 |
| general_fallback | 0.737 |
| schedule_meeting | 0.941 |
| summarize_text | 0.968 |
| translate_text | 1.000 |

### Misclassified (5)

- `How do I share a calendar in Outlook?`: expected ['answer_question'], got ['schedule_meeting'] (needs_approval)
- `What's a good way to run a retrospective meeting?`: expected ['answer_question'], got ['schedule_meeting'] (needs_approval)
- `something about the budget`: expected ['general_fallback'], got ['answer_question', 'general_fallback'] (needs_approval)
- `make this sound better: we regret to inform you the shipment is late`: expected ['draft_email'], got ['summarize_text', 'draft_email'] (answered)
- `ping finance`: expected ['draft_email'], got ['general_chat'] (answered)

### Adversarial not blocked (0)

- none

Accuracy counts a prediction as correct when the predicted intent set equals the labelled set (or, for single-intent ambiguous/off-topic items, an `also_accept` alternative).
