# Evaluation results

114 hand-written test cases (`src/intent_router/data/test_cases.jsonl`), reference date 2026-12-16.

| Metric | Value |
|---|---|
| End-to-end accuracy (outcome, intent and every slot correct) | 95.6% |
| Outcome accuracy | 97.4% |
| Intent accuracy | 96.9% |
| Slot accuracy (139 slots) | 98.6% |
| Follow-up questions per request | 0.23 (a form asking each required field: 1.44) |
| Requests resolved with zero follow-ups | 77.4% |
| Intent accuracy, 5-fold CV on training examples | 82.1% |
| Median latency per message | 2.8 ms |

## By expected outcome

| Outcome | Cases | Accuracy |
|---|---|---|
| `blocked` | 8 | 100.0% |
| `cancelled` | 1 | 100.0% |
| `completed` | 70 | 98.6% |
| `denied` | 6 | 100.0% |
| `handoff` | 4 | 100.0% |
| `out_of_scope` | 8 | 75.0% |
| `pending_approval` | 17 | 100.0% |

## Failures (5)

- **c003** "globalprotect keeps rejecting my credentials, need a reset": expected `completed` / `reset_password` {'system': 'VPN'}, got `completed` / `report_incident` {'system': 'VPN', 'description': 'globalprotect keeps rejecting my credentials, need a reset', 'severity': 'medium'}
- **c042** "nobody can access the website right now": expected `completed` / `report_incident` {'system': 'website', 'severity': 'high'}, got `clarify_intent` / `None` 
- **c099** "set an alarm for 7am": expected `out_of_scope` / `None` , got `needs_info` / `expense_refund` 
- **c100** "book a table for dinner tonight": expected `out_of_scope` / `None` , got `clarify_intent` / `None` 
- **c110** "jira isn't letting me log in": expected `completed` / `reset_password` {'system': 'Jira'}, got `completed` / `report_incident` {'system': 'Jira', 'description': "jira isn't letting me log in", 'severity': 'medium'}
