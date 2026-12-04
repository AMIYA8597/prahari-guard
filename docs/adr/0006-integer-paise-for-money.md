# ADR-0006: Integer Paise for All Monetary Amounts

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Amiya Chowdhury

## Context

Payment interception, SOP hold caps (₹1,000 minimum, balance capping), pro-rata HAIRCUT taint propagation, and NCRP/STR reporting require exact rupee-and-paisa conservation without rounding drift.

## Decision

Represent all stored and transmitted monetary amounts as **integer paise** (`Paise` `NewType` over `int` in Python; `bigint` in Postgres; `*_paise` JSON fields in APIs). Floating-point numbers are permitted only for statistical calculations (e.g., log-amount Welford z-scores), never for monetary balances, transfers, or allocations. Pro-rata splits use integer largest-remainder allocation (`largest_remainder_allocate`). Indian digit-grouping formatting (`₹1,23,456.78`) occurs strictly at display/edge boundaries.

## Alternatives Considered

- **`Decimal` everywhere:** Rejected because `Decimal` requires serialization conventions across JSON/asyncpg, invites mixed-precision rounding inconsistencies, and is slower in tight scoring/trace loops than 64-bit integer arithmetic.
- **`float` rupees:** Rejected immediately due to IEEE-754 binary representation error breaking exact conservation invariants.

## Consequences

- **Positive:** Exact conservation (`Σ seeds == Σ remaining + exited + untraceable + dropped`) holds down to 1 paisa; simpler Postgres `CHECK (amount_paise > 0)` constraints.
- **Negative / Trade-offs:** API consumers and scripts must pass integer paise (`₹10,000` = `1000000`).
- **Follow-up / Revisit Trigger:** Multi-currency support (out of scope for domestic UPI/IMPS/NEFT/RTGS) would add an explicit currency code alongside minor units.
