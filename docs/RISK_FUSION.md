# PRAHARI — Risk Fusion & Inference Contract Design

> **Milestone 0 Deliverable** | Separating Risk Estimation from Deterministic Policy Execution

---

## 1. Purpose & Architectural Separation

`RiskFusionProvider` combines:
1. **Payer APP Risk Assessment** (`PayerRiskAssessment` from Path A LightGBM + Calibrator)
2. **Beneficiary Mule Risk Assessment** (`BeneficiaryRiskAssessment` from Path B cached `mule_scores`, `consortium_identifiers`, `mobile_risk`, `revoked_mobiles`)

It produces a structured `CombinedRiskAssessment` **without** encoding bank intervention policies (`ALLOW`, `DELAY`, `HOLD_FOR_REVIEW`, `DECLINE`). Those remain strictly in `prahari.domain.policy.evaluate_policy`.

---

## 2. Explicit Signal Statuses & Fallback Rules

Every component assessment carries an explicit `SignalStatus`:
- `AVAILABLE`: Validated champion/approved model output within freshness SLA.
- `STALE`: Cached snapshot (e.g., `mule_scores.computed_at` older than configured `beneficiary_max_age_hours`).
- `UNAVAILABLE`: Model artifact missing, timeout exceeded, or beneficiary external/unknown.
- `INVALID`: Feature schema mismatch, non-finite output, or artifact SHA-256 verification failure.
- `FALLBACK_USED`: Deterministic `BaselinePayerModel` / `BaselineMuleModel` substituted because primary ML artifact failed validation or timed out.

**Non-negotiable Rule:** Never silently replace a missing or failed model output with `0.0` risk while pretending status is `AVAILABLE`. Missingness and staleness are recorded in `missing_signals`, `confidence_status`, and `degraded` flags so `Policy DSL` (`system.degraded`) and analysts see the true state.

---

## 3. Fusion Strategies (Empirically Compared)

1. **Calibrated Weighted Combination:** `w_p * p_payer + w_b * p_payee` (after verifying both component scores are probability-calibrated on the same scale, avoiding double-counting when `payee_local_mule_score` is already an input feature to the payer model!).
   - *Anti-Double-Counting Design:* In the hybrid architecture, `payer_app_risk` can be trained **without** `payee_local_mule_score` (or with explicit ablation) when fused downstream, or fusion uses residual/orthogonal weighting calibrated on a held-out validation split.
2. **Maximum-Risk / Noisy-OR Combination:** `1 - (1 - p_payer) * (1 - p_payee)` or `max(p_payer, p_payee)` (matching Part 1's `fuse_payee_risk` philosophy for consortium/revoked overrides).
3. **Logistic-Regression Meta-Fusion:** Fit on out-of-fold calibrated `(p_payer, p_payee, freshness_flags)` on the validation split (never test split).

---

## 4. Contract Mapping to Part 1 (`PaymentScoringService`)

Part 1 `PaymentScoringService` persists:
- `payer_score` (`Numeric(5,4)`), `payee_score` (`Numeric(5,4)`), `payer_model`, `payee_model`
- `reason_codes` (`ARRAY(Text)`), `feature_schema_version`, `feature_snapshot` (`JSONB`), `degraded` (`bool`)
- `shadow_scores` (`prahari.shadow_scores`)

Layer 2 providers plug into `ScoringConfigDeps` / `InferenceRegistry` so Part 1 receives calibrated scores, `model_label` (`<name>@<version>`), bounded `top_reasons`, and explicit `degraded` status while preserving 100% compatibility with existing `/v1/payments/score` API schemas (`docs/openapi.json`).
