## What & Why

<!-- Briefly describe what this PR changes and why. -->

## Phase

<!-- e.g. Phase B0 — Repository bootstrap and engineering tooling -->

## Tests Added / Executed

- [ ] `uv run poe check` (fmt-check, lint, type, unit + property tests)
- [ ] `uv run poe sec` (bandit, pip-audit)
- [ ] `uv run poe test-int` (integration + API tests, when applicable)

## Outputs / Evidence

<!-- Paste summary of test counts, coverage, or relevant command outputs. -->

## Rules Checklist (R1–R31 spot-check)

- [ ] No hardcoded or fabricated responses; no `pass`/`...`/`NotImplementedError` stubs reachable from endpoints/jobs
- [ ] Money is integer paise (`int`/`bigint`); no floats/Decimals for stored amounts
- [ ] All datetimes are timezone-aware UTC; business rules use injected `Clock` and `Asia/Kolkata`
- [ ] `docs/` and `docs/progress.md` updated in the same commit
- [ ] No `.env`, keys, tokens, or real PII in `git diff`
