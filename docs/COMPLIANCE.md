# Compliance controls

This document maps each control to the code that enforces it and the test that proves it.

| Control | How it is enforced | Code | Test |
|---|---|---|---|
| Policy check before every action | `PolicyEngine.decide` runs before any tool call; the strictest effect wins | `router.py` `_advance`, `policy.py` | `test_policy_strictest_effect_wins`, `test_policy_denial` |
| Human-in-the-loop for risky actions | `require_approval` puts the action in a queue; tools run only after `decide_approval` | `approvals.py`, `router.decide_approval` | `test_approval_flow_end_to_end` |
| Rejected actions never run | a rejection records the decision and returns without calling the tool | `router.decide_approval` | `test_rejected_approval_does_not_execute` |
| Separation of duties | the queue refuses an approver who is the requester (case-insensitive) | `ApprovalQueue.decide` | `test_separation_of_duties_and_single_decision` |
| One decision per request | a decided request cannot be decided again | `ApprovalQueue.decide` | same |
| Users act only on their own accounts | `password-owner-only` rule with `neq_requester` | `configs/policies.yaml` | `test_policy_requester_check_is_case_insensitive` |
| Tamper-evident audit trail | SHA-256 hash chain over JSONL; `verify()` names the first bad record | `audit.py` | `test_audit_chain_detects_tampering`, `test_audit_detects_deleted_record` |
| Data minimisation in logs | emails, phone numbers, card numbers and SSNs are masked before writing | `guardrails.redact`, `audit._scrub` | `test_audit_log_has_no_raw_pii`, `test_redaction` |
| Sensitive data refused at input | card numbers (Luhn-valid) and SSNs block the message | `guardrails.check_input` | `test_card_and_ssn_blocked_but_normal_numbers_pass` |
| Prompt-injection resistance | override and bypass phrases are blocked before classification | `guardrails.check_input` | `test_prompt_injection_blocked` |
| Bounded automation | at most 2 follow-up questions, then a human agent takes over | `router.max_followups` | `test_handoff_after_max_followups` |
| Explainability | every response carries the policy rule IDs and reasons that decided it | `Response.policy` | `test_policy_denial` |

## Not yet covered

- **Approver authorisation.** The required approver role is recorded, but the queue does not check that the approver actually holds that role. A deployment should connect it to the identity provider.
- **Retention.** The audit log only grows. Retention and archiving periods depend on the organisation.
- **Authentication.** The API trusts the `user` field. Put it behind your SSO or an API gateway.
