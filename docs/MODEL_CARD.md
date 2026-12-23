# PRAHARI Model Cards

> **Synthetic Training Disclosure:** All v1 Part 2 models listed below were trained exclusively on synthetic **ScamWorld (`scamworld-v1.1.0`)** datasets built cleanly with zero PII (`PRBA`–`PRBD` fictional bank codes). Before production deployment on live banking traffic, each model must be re-trained, re-calibrated, slice-evaluated, and signed off on bank-approved historical data.

---

## Model Card 1: `payer_app_risk` (`payer-lgbm-v1`)

| Field | Value |
| --- | --- |
| **Model Name & Version** | `payer_app_risk` / `payer-lgbm-v1` |
| **Kind & Architecture** | `PAYER_APP` / Monotonic-Constrained LightGBM Classifier + ONNX Runtime CPU + Sigmoid Calibrator (chosen out-of-fold vs isotonic) |
| **Feature Schema** | `fs-2` (`38` numeric + boolean + session features; strictly derived from Part 1 `FeatureSchemaFs1` + request context) |
| **Intended Use** | Real-time payment risk scoring for Authorised Push Payment (APP) social-engineering patterns (`digital arrest`, `investment scam`) integrated into Part 1 `PaymentScoringService`. |
| **Prohibited / Out-of-Scope Uses** | Autonomous blocking/declining/freezing without Part 1 deterministic Policy DSL; standalone creditworthiness, lending, or demographic profiling. |
| **Primary Metrics (Test, n=3,442, 27 pos.; 2026-12-13 integrity retrain)** | PR-AUC `0.7438` (was `0.9850` with a label-derived payee feature), ROC-AUC `0.9901`, Brier `0.0033`, ECE `0.0026`, Recall@1% budget `0.6667`, FP/1k legit `0.88`, Hard-Negative FPR `0.0034`. Calibration on unseen `val`: Brier `0.0034`, ECE `0.0074`. `leakage_checks_passed` computed: true. |
| **Latency (CPU ONNX + SHAP)** | `p50 = 1.09 ms`, `p95 = 1.18 ms`, `p99 = 1.25 ms` (`ai/artifacts/reports/full_evaluation_summary.json`, `payer_latency_cpu`) (`< 100 ms` budget). |
| **Explainability** | Local `TreeExplainer` SHAP top-3 contributions mapped to `ReasonContributionItem` with separate analyst vs customer text and non-causal guardrails. |
| **Fallback Behaviour** | Explicit automatic fallback to Part 1 `BaselinePayerModel` (`status="FALLBACK_USED"`) if ONNX/LightGBM artifact fails checksum, schema check, or timeout budget. |
| **Artifacts & Checksums** | Manifest [payer-lgbm-v1.manifest.json](../ai/artifacts/manifests/payer-lgbm-v1.manifest.json) |

---

## Model Card 2: `payee_mule_risk` (`mule-hybrid-v1` + `graphsage-v1`)

| Field | Value |
| --- | --- |
| **Model Name & Version** | `payee_mule_risk` / `mule-hybrid-v1` (selected variant `A6`: tabular + graph stats + out-of-fold `gat-v1` score) |
| **Kind & Architecture** | `PAYEE_MULE` / 2-layer `HeteroGAT` trained on the train-cutoff graph, stacked as one out-of-fold score into XGBoost + sigmoid calibrator |
| **Feature Schema** | `mule-v1` (`33` tabular features, of which the `MuleFeatureVector` fields use backend serving definitions + `11` graph stats + `1` GNN score = `45` features) |
| **Intended Use** | Periodic/batch mule network scoring & `BeneficiaryRiskAssessment` snapshot refresh consumed by `SnapshotBeneficiaryRiskProvider` and `RiskFusionService`. |
| **Prohibited / Out-of-Scope Uses** | Direct autonomous account freeze/lien execution or FIU-IND STR submission without compliance review and Part 1 hold workflows. |
| **Primary Metrics (Entity-Disjoint Test, n=109, 9 mules)** | Selected on **validation** PR-AUC (`0.9821`). Test: `A6` PR-AUC `0.9889`, Brier `0.0193`, Hard-Negative FPR `0.1111`. Val calibration: Brier `0.0236`, ECE `0.0663`. Tabular XGBoost `A3` PR-AUC `0.3089` (hybrid suite) / `0.3473` (tabular-only, was `0.7314`). Earlier `A5 = 1.0000` was selected on test and is withdrawn. |
| **Limitation on Graph Signals** | Co-device, co-IP, and shared mobile identifier edges indicate structural correlation only and must not be represented as proof of common human ownership. |
| **Artifacts & Checksums** | Manifests [mule-hybrid-v1.manifest.json](../ai/artifacts/manifests/mule-hybrid-v1.manifest.json), [mule-xgb-tabular-v1.manifest.json](../ai/artifacts/manifests/mule-xgb-tabular-v1.manifest.json) |

---

## Model Card 3: `hetero_graph_encoder` (`graphsage-v1` vs `gat-v1`)

| Field | Value |
| --- | --- |
| **Architecture & Snapshot** | 2-layer `HeteroGraphSAGE` & `HeteroGAT` over PyTorch Geometric `HeteroData` (`ACCOUNT`, `DEVICE`, `MOBILE_IDENTIFIER`, `INSTITUTION`), bounded strictly by `cutoff_ts` |
| **Benchmark Results (n=109, 9 pos.; trained on train-cutoff graph)** | `HeteroGraphSAGE`: PR-AUC `1.0000`, F1 `1.0000`, Brier `0.0009`, `1.15 s` train, `461.7 MB` peak RSS. `HeteroGAT`: PR-AUC `1.0000`, F1 `0.8182`, Brier `0.0250`, `2.50 s` train, `473.7 MB` peak RSS. 9 positives: do not read as production separation. |
| **Deployment Role** | Periodic GNN score generator feeding the hybrid stacker (`A6` selected); **never** executed synchronously in real-time payment scoring. |

---

## Model Card 4: `risk_fusion` (`fusion-v1`)

| Field | Value |
| --- | --- |
| **Module & Strategy** | [risk_fusion.py](../ai/fusion/risk_fusion.py) — Calibrated weighted combination (`0.55` payer + `0.45` beneficiary) with `max_risk`/`noisy_or` comparison modes, explicit `STALE`/`UNAVAILABLE`/`FALLBACK_USED` attenuation, and consortium/revoked-mobile floor (`0.95`–`0.97`). |
| **Boundary** | Sets `policy_evaluation_required=True`; delegates `STEP_UP` / `DELAY` / `TRUSTED_CONFIRM` / `HOLD_FOR_REVIEW` / `DECLINE` exclusively to Part 1 Policy DSL ([default_v1.yaml](../backend/config/policy/default_v1.yaml)). |
| **Missing-Signal Guarantee** | Missing beneficiary scores never coerce to `0.0` with `AVAILABLE` status; confidence drops to `MEDIUM` or `DEGRADED` and `missing_signals` lists `beneficiary:UNAVAILABLE`. |
