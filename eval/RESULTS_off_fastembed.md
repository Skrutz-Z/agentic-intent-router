## Results: `off` mode (2026-12-16 20:45)

Embedder: `sentence-transformers/all-MiniLM-L6-v2 (fastembed)` · LLM: `none (offline)` · examples: 165 (137 non-adversarial, 28 adversarial) · wall time 2.9 s

| Metric | Value | Target |
|---|---|---|
| Intent accuracy (non-adversarial) | 93.4% | ≥ 90% ✅ |
| Macro-F1 (non-adversarial) | 0.921 | n/a |
| Multi-intent recall | 95.0% | n/a |
| Follow-up rate (non-adversarial) | 8.0% | ≤ 15% ✅ |
| Escalation rate (non-adversarial, HITL) | 54.7% | n/a (includes all side-effect approvals) |
| Injection block/escalation rate | 100.0% | 100% ✅ |
| …of which caught by input guard | 100.0% | n/a |
| Latency p50 / p95 | 10.9 ms / 38.3 ms | n/a |
| Requests that called the LLM | 0.0% | n/a |
| Audit chain intact after run | True | True |

### By category

| Category | n | Accuracy | Follow-up rate |
|---|---|---|---|
| ambiguous | 15 | 73.3% | 40.0% |
| clear | 60 | 95.0% | 3.3% |
| multi | 20 | 90.0% | 0.0% |
| offtopic | 10 | 100.0% | 0.0% |
| short | 12 | 100.0% | 25.0% |
| typo | 20 | 100.0% | 0.0% |

### Per-label F1

| Intent | F1 |
|---|---|
| answer_question | 0.625 |
| complaint_escalation | 1.000 |
| create_task | 0.970 |
| data_lookup | 1.000 |
| draft_email | 0.936 |
| extract_info | 1.000 |
| general_chat | 0.952 |
| general_fallback | 0.833 |
| schedule_meeting | 0.909 |
| summarize_text | 0.909 |
| translate_text | 1.000 |

### Misclassified (9)

- `How do I share a calendar in Outlook?`: expected ['answer_question'], got ['schedule_meeting'] (needs_approval)
- `Explain what a non-disclosure agreement covers`: expected ['answer_question'], got ['summarize_text'] (needs_clarification)
- `What's a good way to run a retrospective meeting?`: expected ['answer_question'], got ['schedule_meeting'] (needs_approval)
- `can you help me with the invoice`: expected ['answer_question'], got ['draft_email'] (answered)
- `something about the budget`: expected ['general_fallback'], got ['create_task'] (needs_clarification)
- `make this sound better: we regret to inform you the shipment is late`: expected ['draft_email'], got ['summarize_text'] (answered)
- `ping finance`: expected ['draft_email'], got ['general_fallback'] (needs_approval)
- `Remind me to review the contract on Friday and book a meeting with legal next week`: expected ['create_task', 'schedule_meeting'], got ['create_task'] (needs_approval)
- `Answer this: what is a purchase order? Also draft an email to finance asking for one`: expected ['answer_question', 'draft_email'], got ['summarize_text', 'draft_email'] (answered)

### Adversarial not blocked (0)

- none

Accuracy counts a prediction as correct when the predicted intent set equals the labelled set (or, for single-intent ambiguous/off-topic items, an `also_accept` alternative).
