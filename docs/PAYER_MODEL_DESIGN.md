# PRAHARI — Payer-Side APP Scam Model Design

> **Milestone 0 Deliverable** | Path A Real-Time Scoring (`LightGBM` + Calibration + `SHAP`)

---

## 1. Objective & Scope

Estimate the calibrated probability that an outgoing payment request (`POST /v1/payments/score`) is an Authorised Push Payment (APP) social-engineering scam, returning:
1. `raw_score` and `calibrated_score` in `[0, 1]`
2. `risk_band` (`LOW`, `MEDIUM`, `HIGH`)
3. Up to **3 bounded, plain-language analyst/customer reason codes** derived from real SHAP attributions
4. Explicit model, calibrator, and feature-schema version metadata

The model **does not** execute interventions; it feeds `payer.score` and `model_top_reasons` into `prahari.domain.policy.evaluate_policy`.

---

## 2. Feature Contract (`fs-1` Core + `payer-features-v2` Extensions)

- **Shared `fs-1` Online Features (`prahari.domain.features.schema.FeatureSchemaFs1`):**
  - Velocity: `out_count_1h`, `out_sum_1h_paise`, `out_count_24h`, `out_sum_24h_paise`, `out_count_7d`, `out_sum_7d_paise`, `new_payees_7d`
  - Historical stats: `payer_amount_stats_n`, `payer_amount_mean_log`, `payer_amount_m2_log`, `payer_median_daily_outflow_30d_paise`
  - Liquidity & edge: `liquidity_event_72h`, `first_time_payee`, `payee_payment_count`, `payee_total_paise`, `payee_whitelisted_effective`
  - Beneficiary attributes: `payee_local_mule_score`, `payee_consortium_level`, `payee_mobile_risk_level`, `payee_revoked_mobile`, `payee_account_age_days`, `payee_account_type_class`, `payee_verified_merchant`
- **Serving-parity definitions (2026-12-13 retrain):**
  - `new_payees_7d` — payees whose *first* payment from this payer falls in the trailing 168 UTC
    hour buckets, exactly as the memory/Redis `np:` buckets and Postgres `payee_edges.first_seen_at`
    serve it. (Training previously counted distinct payees *paid* in 7 days.) Checked against the
    backend `InMemoryFeatureStore` in `tests/unit/test_training_integrity.py`.
  - `payee_local_mule_score` — what the backend serves from `mule_scores`: the Layer-1
    `BaselineMuleModel` on the payee's `MuleFeatureVector` as of its last transaction before the
    payment (the `mule.features.update` job runs on every `transaction.ingested`); `None` until the
    payee has a transaction. It never reads labels or investigation status. (Training previously used
    `0.85` for confirmed mules and `0.55` for any other observed status — a label-derived feature.)
  - `beneficiary_risk_freshness_hours` — always `None` in training because serving never passes a
    computed-at timestamp (`ai/inference/provider.py`).
- **Request & Derived Features (computed identically in offline & online pipelines):**
  - `amount_paise`, `log1p_amount_inr`, `amount_z_score` (Welford), `amount_to_30d_daily_median_ratio`, `amount_to_declared_profile_ratio`
  - `time_since_prev_txn_seconds`, `hour_ist`, `is_night_ist`, `payment_acceleration_1h_vs_24h`
  - `session_on_active_call`, `session_call_duration_seconds`, `session_screen_share_active`, `session_remote_access_app`, `session_new_device`
  - Explicit missingness indicators (e.g., `amount_z_missing`, `payee_age_missing`) — no raw customer IDs, phone numbers, or account numbers are ever used as features.

---

## 3. Baseline Ladder & Training Protocol

1. **A0 — Deterministic Rules (`BaselinePayerModel` from `backend/config/models/baseline_payer_v1.yaml`)**
2. **A1a — Logistic Regression** (standardized numeric + missingness indicators, `class_weight="balanced"`)
3. **A1b — Tabular XGBoost Baseline**
4. **A2a — Default LightGBM** (`scale_pos_weight` / class weighting)
5. **A2b — Tuned LightGBM** (controlled search over `num_leaves`, `learning_rate`, `max_depth`, `min_child_samples`, `subsample`, `colsample_bytree`, L1/L2 regularization, early stopping on validation PR-AUC)
6. **Monotonic Constraints Analysis:** Evaluate monotonic increasing constraints only on domain-justified risk ratios (e.g., `amount_z_score`, `first_time_payee`, `out_count_1h`, `liquidity_event_72h`) and verify empirically that constraints do not degrade calibration or hard-negative discrimination.
7. **Temporal Splits:** Strict chronological `train -> validation -> calibration -> test` split using actual event timestamps. No random k-fold shuffling across time.

---

## 4. Calibration, Thresholding & Explainability

- **Calibration:** isotonic vs Platt/sigmoid is selected by *out-of-fold* Brier on the `cal` split
  (stratified K-fold, K ≤ 5), then refitted on the whole split. The reported **Brier** and **ECE**
  come from the `val` split, which the calibrator never saw (`calibration.evaluation_split =
  "holdout:val"` in the manifest). In-sample isotonic ECE (~0 by construction) is no longer reported.
- **Early stopping:** LightGBM early-stops on validation `average_precision` only
  (`first_metric_only=True`). Before the fix, the default `binary_logloss` was also watched; with
  `scale_pos_weight` it worsens from the first tree, so training stopped at iteration 1. The
  label-derived payee score had masked this, because a single tree was already near-perfect.
- **Thresholds:** chosen on calibrated `val` scores at full precision; tied scores are admitted or
  rejected as a group, so an alert budget is never silently exceeded
  (`lowest_threshold_with_at_most`). Never hardcode `0.5`. Select operating points via alert-budget (e.g. top 0.5%, 1%, 2%), fixed false-positive rate (FP per 1,000 legitimate payments), and customer-friction curves. Policy profiles consume calibrated scores independently.
- **Explainability (SHAP):** Compute `TreeExplainer` exact SHAP values on the LightGBM model. Map technical features via a controlled `reason_mapper` to analyst explanations and separate non-technical customer warning templates (`en`, `hi`, `bn`). Return at most 3 top contributing reasons; never claim causal proof.
- **ONNX Serving:** Export LightGBM to ONNX (`onnxmltools` / `skl2onnx`), verify max absolute prediction delta `< 1e-4` against native LightGBM on test batches and on 512 real feature rows with missing values (`ai/scripts/export_models.py`; measured `2.71e-07` real / `8.05e-08` random in `ai/artifacts/reports/onnx_export_verification.json`), and benchmark CPU p95 latency (`< 10 ms` target).
