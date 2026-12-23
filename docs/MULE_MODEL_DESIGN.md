# PRAHARI — Mule-Account Detection Model Design

> **Milestone 0 Deliverable** | Path B Periodic Account-Level Mule Risk Scoring (`Tabular XGBoost` + `GraphSAGE/GAT` Hybrid)

---

## 1. Objective & Prediction Target

Compute calibrated **account-level** mule involvement probabilities (`[0, 1]`) on periodic batches (or triggered by `transaction.ingested` / `mule.features.update`), outputting:
- Versioned `MuleRiskAssessment` snapshots persisted via `CasesRepository.upsert_mule_evaluation` into `prahari.mule_features` and `prahari.mule_scores`.
- Bounded analyst reason codes + linked graph evidence (`supporting_accounts`, `supporting_txns`, `relationship_type`, `time_window`).

**Target Definition:** Account-level confirmed or ground-truth synthetic mule involvement (`is_mule_account`), strictly separated from transaction-level APP victim labels and evaluated under both `ground_truth_label` and delayed `observed_label`.

---

## 2. Feature Groups (Parity with `MuleFeatureVector` + Extended Graph Features)

1. **Core `MuleFeatureVector` (`fs-1`):**
   - `account_age_days`, `credits_24h_count`, `credits_24h_paise`, `distinct_payers_24h`, `distinct_payer_banks_24h`, `pass_through_ratio_1h`, `median_dwell_minutes`, `credits_30d_paise`, `declared_ratio_30d`, `dormant_reactivated`, `new_device_before_burst`
   - **Serving parity (2026-12-13 retrain):** these ten fields (plus `credits_30d_paise`, exposed to the
     model as `incoming_amount_30d_paise`) are computed by
     [serving_parity.py](../ai/features/mule/serving_parity.py), which mirrors the backend
     `InMemoryFeatureStore.compute_mule_features` exactly and re-uses the backend's own
     `InflowQueue` / `update_dwell` / `weighted_median`. `tests/unit/test_training_integrity.py`
     asserts field-by-field equality against the backend store on ScamWorld accounts.

     | Field | Backend (serving) definition, now also used in training | Previous AI definition (removed) |
     | --- | --- | --- |
     | `pass_through_ratio_1h` | FIFO fast-out (≤ 1 h dwell) paise of debits in the last 24 h / credits_24h paise; queue built over the last 72 h; `None` without credits | fast-out / matched paise over 72 h |
     | `dormant_reactivated` | age ≥ 90 d AND a credit in the last 24 h AND no activity in [now−90 d, now−24 h) | ≥ 3 txns in 24 h after a ≥ 10-day gap |
     | `new_device_before_burst` | a credit in the last 24 h AND the account's own new-device session in the last 72 h | any new device in the last 7 d |
     | `account_age_days`, `credits_24h_*`, `distinct_payer*_24h`, `median_dwell_minutes`, `declared_ratio_30d` | identical windows and boundaries (24 h / 30 d inclusive) | already equivalent |

     All other columns in `MULE_MODEL_TABULAR_FEATURES` (`dormancy_period_days`, HHI concentration,
     burstiness, fragmentation, …) are AI-only analytic features. They are not served online because
     the hybrid mule model runs offline; online scoring uses `BaselineMuleModel` on the vector above.
2. **Extended Account & Fan-In/Fan-Out Features:**
   - Outgoing counts/amounts (1h, 24h, 7d, 30d), unique receiver count, incoming/outgoing HHI concentration, counterparty institution diversity
3. **Pass-Through & Temporal Burstiness Features:**
   - Estimated retained fraction `(in - out) / in` (never treated as recoverable balance), same-day outgoing fraction, inter-arrival coefficient of variation, burstiness index, activity-after-dormancy spike, amount fragmentation (small/round splits)
4. **Graph Statistics & Embeddings:**
   - In/out degree, weighted degrees, 1-hop/2-hop suspicious neighbour counts (computed strictly with `t < cutoff_ts` to avoid label leakage), shared-device/shared-mobile counts, and 32–64 dim GraphSAGE or GAT embeddings.

---

## 3. Baseline Ladder & Empirical Ablation Protocol

All models are trained and evaluated on identical **temporal + entity-disjoint** splits across AMLworld and ScamWorld:

| Stage | Model | Purpose |
| --- | --- | --- |
| A0 | `BaselineMuleModel` (`baseline_mule_v1.yaml`) | Deterministic Part 1 rule/prior baseline |
| A1 | Logistic Regression (tabular mule features) | Linear baseline |
| A3 | XGBoost (tabular mule features only) | Strong tabular benchmark |
| A4 | XGBoost + engineered graph statistics | Measures value of explicit structural features |
| A5 | XGBoost + GraphSAGE embeddings (+ tabular/stats) | Measures value of inductive neighbourhood message passing |
| A6 | XGBoost + GAT embeddings (+ tabular/stats) | Measures value of attention-weighted neighbourhood aggregation |

If GNN embeddings do not improve PR-AUC or recall-at-budget (e.g., top 0.5% daily alert budget) over A4 on a given dataset, that finding is reported honestly without forcing deployment.

---

## 4. Hard Negatives & Evaluation

- **Hard Negatives:** Kirana merchants (high legitimate fan-in), salary-day spikes, rent collectors, festival spikes, business settlements, legitimate refunds. Evaluation explicitly reports false-positive rate on hard-negative cohorts alongside overall PR-AUC, recall@0.5% alert budget, time-to-detection from first illicit credit, and share of downstream chain hops detected.
- **Calibration:** isotonic vs sigmoid is chosen by *out-of-fold* Brier on the dedicated `cal` split
  (stratified K-fold, refit on the whole split); Brier/ECE are then reported on `val`, which the
  calibrator never saw. Thresholds are chosen on calibrated `val` scores (ties kept whole).
- **Leakage gate:** `leakage_checks_passed` is computed by
  [leakage_checks.py](../ai/evaluation/leakage_checks.py) (label-named columns, split ordering,
  entity-disjoint splits, and truncation invariance on label-scrubbed data). The registry refuses to
  register a manifest whose checks fail.
