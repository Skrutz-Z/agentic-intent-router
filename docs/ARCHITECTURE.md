# Architecture

## Request lifecycle

A session is a small state machine with three states: `idle`, `awaiting_intent` (the router asked "A or B?") and `awaiting_slots` (it asked for missing details). Every message passes the guardrails first, whatever the state.

| State | Input | Result |
|---|---|---|
| `idle` | a new request | classify, then extract slots, ask, check policy and act |
| `awaiting_intent` | "1", "the second", words from a label, or a slot that fits one option | resolve, then continue |
| `awaiting_intent` | a clearly different request | start over with it |
| `awaiting_intent` | an unclear reply | ask once more, then hand off |
| `awaiting_slots` | an answer | fill the asked slots, then continue |
| `awaiting_slots` | a clearly different request | start over with it |
| any | "cancel", "never mind" | cancelled |

Whatever happens, the session resets after a final outcome (completed, pending approval, denied, blocked, out of scope, handoff or cancelled).

## Design decisions

**A classifier plus rules, not an LLM for everything.** Routing has to be fast, cheap, deterministic and testable. A linear model over TF-IDF features answers in milliseconds on a CPU and gives the same answer every time, so the evaluation can run in CI. The `rank()` interface is small, so a local LLM (`OllamaClassifier`) can replace the model without touching the rest.

**Slot evidence in routing.** With few training examples the classifier is often right but unsure, at around 0.3–0.4 probability. If the text already fills an intent's required, checkable slots (a catalogue item, an amount, a ticket ID), that is independent evidence. The router adds `weight × share of those slots filled` to each intent's score. Free text is not counted, because it always "matches".

**Thresholds tuned on training data, not on the test set.** `tune.py` runs 5-fold cross-validation over the training examples and grid-searches the accept, margin, reject and evidence-weight values. It scores a wrong action at −3 and a question at 0. The chosen defaults are `accept=0.35`, `margin=0.1`, `reject=0.25` and `evidence_weight=0.3`.

**One combined follow-up question.** Asking for date *and* time in one message halves the round trips compared with a form. A hard limit of 2 questions per request, after which a human takes over, keeps a confused session from looping.

**Changing topic needs strong evidence.** While waiting for an answer, a reply only counts as a new request if the model is at least 60% sure of a different intent, or the reply fills a slot of that intent. Without this, a vague reply such as "something" was being taken as a new incident report.

**Policies as data.** Rules are YAML with a fixed set of operators, so compliance owners can read and change them in review, and user input is never executed as code. The strictest effect wins, so adding a rule can only make the system safer.

**Separation of duties in the queue, not the caller.** The approval queue refuses self-approval itself, so the CLI, the API and any future channel can't bypass it.

**A hash-chained audit log over a plain log.** Each JSONL record carries the SHA-256 of the previous record. Editing, reordering or deleting any line breaks the chain from that point. PII is masked before hashing, so the log never holds raw emails, phone numbers or card numbers.

## Extending

| To add… | Do this |
|---|---|
| an intent | add it to `configs/intents.yaml` with examples, slots and a tool name, then register the tool |
| a policy | add a rule to `configs/policies.yaml` |
| a slot type | add a parser in `slots.py`, handle it in `extract_slot`, and add it to `_SLOT_TYPES` in `config.py` |
| a real integration | `ToolRegistry.register("tool_name", fn)` where `fn(slots, requester) -> {"message": ...}` |
| a different model | any object with `rank(text) -> [(intent, probability), ...]` |
