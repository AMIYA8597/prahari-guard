# ADR-0010: Baseline Heuristic Models Behind Scoring Ports in Layer 1

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Amiya Chowdhury

## Context

PRAHARI must operate end to end in Layer 1 (real-time payer interception, payee mule scoring, alert raising, and policy evaluation) before Layer 2 trains LightGBM/GNN ONNX models on the ScamWorld simulator. Rules R1 and R2 forbid fake/hardcoded API responses and empty placeholder stubs.

## Decision

Define pure `PayerRiskModel` and `MuleRiskModel` `Protocol` ports in `domain.scoring`, and ship **real, deterministic logistic-of-weighted-sum baseline models** (`baseline_payer_v1.yaml`, `baseline_mule_v1.yaml`) in Layer 1. Every weight and indicator threshold lives in versioned YAML, computes reproducible scores and ranked `ReasonContribution` codes from real extracted features, and carries an explicit metadata note stating it is a hand-set heuristic prior (not learned).

## Alternatives Considered

- **Returning dummy/random scores until Layer 2:** Rejected under R1 (never fabricate responses) and R2 (no placeholder implementations).
- **Training ML models inside Layer 1:** Rejected to keep Layer 1 focused on backend engineering, database correctness, and clean ports without mixing training pipelines into the API codebase.

## Consequences

- **Positive:** Full end-to-end scoring, policy evaluation, shadow scoring, and golden-hour scenarios work immediately in Layer 1 with pinned, explainable unit tests.
- **Negative / Trade-offs:** Baseline weights are domain priors, not calibrated probabilities on real or simulated distributions, until Layer 2 promotes ONNX champions.
- **Follow-up / Revisit Trigger:** Layer 2 plugs an `OnnxRiskModel` adapter behind the same `PayerRiskModel` / `MuleRiskModel` protocols and promotes it via `/v1/admin/models/{id}:promote`.
