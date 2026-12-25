# Contributing

Bug reports, new intents, new slot types and real tool integrations are all welcome.

## Setup

```bash
git clone https://github.com/Skrutz-Z/agentic-intent-router.git
cd agentic-intent-router
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

## Before opening a pull request

```bash
ruff check .
ruff format .
pytest -q
intent-router eval
```

CI runs all four and fails if end-to-end accuracy drops below 90%.

## Rules for the evaluation set

- Never tune thresholds on `data/test_cases.jsonl`. Use `python -m intent_router.tune`, which only uses the training examples.
- When you add an intent, add test cases phrased differently from its training examples.
- If a change makes a test case fail, report it in the pull request. Don't edit the case to match the new behaviour unless the expectation itself was wrong.

## Commit messages

Use the imperative mood and keep the summary short, for example "Add calendar integration for book_room".
