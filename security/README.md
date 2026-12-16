# Security scan reports

Generated 2026-12-15/16. Re-run with the commands in the root README ("Security checks").

| Tool | Report | Result |
|---|---|---|
| pip-audit 2.10.1 (full venv, 116 packages) | `pip-audit.txt` | **No known vulnerabilities** |
| bandit 1.9.4 (`app/ scripts/ eval/`, 3,508 LOC) | `bandit.txt` | **No issues.** 3 documented exceptions (below). |
| detect-secrets 1.5.0 | `detect-secrets-baseline.json` | **0 findings** (`.env` is gitignored and was not created at scan time) |
| pip-licenses 6.0.2 + `scripts/check_licenses.py` | `pip-licenses.md`, `pip-licenses.csv`, `license-check.md` | 112 packages, **0 rejected** |
| ruff 0.17.7 (incl. flake8-bandit `S` rules) | CI | All checks passed |

## Justified exceptions

| Where | Rule | Why it is safe |
|---|---|---|
| `app/audit.py` (INSERT into audit_log) | B608 / S608 | Column names come from the constant `FIELDS` tuple. All values are bound `?` parameters. |
| `scripts/purge.py` ×2 (COUNT / DELETE per table) | B608 / S608 | Table names come from a hard-coded list in the same function. The cutoff is a bound parameter. |

Each line has a `# nosec B608` / `# noqa: S608` marker and a justification comment above it.

## Other notes
- Bandit prints "nosec encountered (B608), but no failed test" warnings for these lines. This is a known bandit quirk with f-strings. Without the markers it reports the same 3 lines as medium severity, so the markers are needed.
- `opentelemetry-api` is pulled in transitively by the ML stack. It is the API package only (no SDK or exporter is installed), so no telemetry is emitted. `HF_HUB_DISABLE_TELEMETRY=1` is also set.
