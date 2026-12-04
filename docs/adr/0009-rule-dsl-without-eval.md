# ADR-0009: Declarative Rule DSL Without eval or Dynamic Code Execution

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Amiya Chowdhury

## Context

Bank admins must be able to author, simulate, shadow-test, and activate payment interception policies (RBI lag thresholds, trusted-person confirmation for 70+/PwD customers, kill-switch overrides, score thresholds) without deploying code changes, while keeping policy evaluation safe, fast (< 1 ms), deterministic, and strictly typed.

## Decision

Implement a **declarative JSON/YAML rule DSL** (`domain.policy`) parsed into an immutable AST of `Condition` nodes (`all`, `any`, `not`, `{fact, op, value}`) validated at load time against a strongly typed **Facts Registry** and `thresholds` dictionary. Evaluate all rules in order (no short-circuiting) with explicit action precedence (`DECLINE > HOLD_FOR_REVIEW > TRUSTED_CONFIRM > DELAY > WARN > ALLOW`) and obligation union. Never use `eval`, `exec`, `jinja` logic evaluation, or dynamic imports.

## Alternatives Considered

- **Python expressions evaluated via `eval` or `asteval`:** Rejected due to code-injection risk, lack of static fact type-checking, and difficulty validating threshold references before activation.
- **Hardcoded Python `if/else` rules:** Rejected because policy versions must be tenant-configurable, content-hashed (`policy_hash`), replay-simulated before maker-checker activation, and instantaneously rollable back.

## Consequences

- **Positive:** Zero arbitrary code execution risk; 100% deterministic replay from stored `feature_snapshot` + `policy_hash`; compile-time rejection of unknown facts or unresolved `$threshold` names.
- **Negative / Trade-offs:** Complex stateful logic must be exposed as named facts in `domain.features` rather than ad-hoc expressions in YAML.
- **Follow-up / Revisit Trigger:** Add new operators or typed facts to the Facts Registry as Layer 2 models introduce additional signals.
