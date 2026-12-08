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
- **Calibration:** Isotonic / Platt calibration fit on validation split; versioned alongside XGBoost artifact.
