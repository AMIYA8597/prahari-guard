# PRAHARI Model Cards

> **Synthetic Training Disclosure:** All v1 Part 2 models listed below were trained exclusively on synthetic **ScamWorld (`scamworld-v1`)** datasets built cleanly with zero PII (`PRBA`–`PRBD` fictional bank codes). Before production deployment on live banking traffic, each model must be re-trained, re-calibrated, slice-evaluated, and signed off on bank-approved historical data.

---

## Model Card 1: `payer_app_risk` (`payer-lgbm-v1`)

| Field | Value |
| --- | --- |
| **Model Name & Version** | `payer_app_risk` / `payer-lgbm-v1` |
| **Kind & Architecture** | `PAYER_APP` / Monotonic-Constrained LightGBM Classifier + ONNX Runtime CPU + Isotonic Calibrator |
| **Feature Schema** | `fs-2` (`38` numeric + boolean + session features; strictly derived from Part 1 `FeatureSchemaFs1` + request context) |
| **Intended Use** | Real-time payment risk scoring for Authorised Push Payment (APP) social-engineering patterns (`digital arrest`, `investment scam`) integrated into Part 1 `PaymentScoringService`. |
| **Prohibited / Out-of-Scope Uses** | Autonomous blocking/declining/freezing without Part 1 deterministic Policy DSL; standalone creditworthiness, lending, or demographic profiling. |
| **Primary Metrics (Test, n=3,309)** | PR-AUC `0.9850` (cal) / `0.9930` (uncal), ROC-AUC `0.9999`, Brier `0.0007`, ECE `0.0020`, Recall@1% budget `1.0000`, Hard-Negative FPR `0.0000`. |
| **Latency (CPU ONNX + SHAP)** | `p50 = 2.39 ms`, `p95 = 11.76 ms`, `p99 = 28.63 ms` (`< 100 ms` budget). |
| **Explainability** | Local `TreeExplainer` SHAP top-3 contributions mapped to `ReasonContributionItem` with separate analyst vs customer text and non-causal guardrails. |
| **Fallback Behaviour** | Explicit automatic fallback to Part 1 `BaselinePayerModel` (`status="FALLBACK_USED"`) if ONNX/LightGBM artifact fails checksum, schema check, or timeout budget. |
| **Artifacts & Checksums** | Manifest [payer-lgbm-v1.manifest.json](file:///d:/work/prahari-Guard/ai/artifacts/manifests/payer-lgbm-v1.manifest.json) |

---

## Model Card 2: `payee_mule_risk` (`mule-hybrid-v1` + `graphsage-v1`)

| Field | Value |
| --- | --- |
| **Model Name & Version** | `payee_mule_risk` / `mule-hybrid-v1` (combining `mule-xgb-tabular-v1` + `graphsage-v1`) |
| **Kind & Architecture** | `PAYEE_MULE` / 2-Layer Inductive `HeteroGraphSAGE` (32-dim account embeddings) + Hybrid XGBoost + Probability Calibrator |
| **Feature Schema** | `mule-v1` (`33` tabular behavioral features + `11` graph neighborhood stats + `32` GraphSAGE embeddings = `76` total features) |
| **Intended Use** | Periodic/batch mule network scoring & `BeneficiaryRiskAssessment` snapshot refresh consumed by `SnapshotBeneficiaryRiskProvider` and `RiskFusionService`. |
| **Prohibited / Out-of-Scope Uses** | Direct autonomous account freeze/lien execution or FIU-IND STR submission without compliance review and Part 1 hold workflows. |
| **Primary Metrics (Entity-Disjoint Test, n=109)** | `A5` Hybrid PR-AUC `1.0000`, Brier `0.0002`, Hard-Negative FPR `0.0000`; Standalone Tabular XGBoost `A3` PR-AUC `0.8981` (hybrid suite) / `0.7314` (tabular-only). |
| **Limitation on Graph Signals** | Co-device, co-IP, and shared mobile identifier edges indicate structural correlation only and must not be represented as proof of common human ownership. |
| **Artifacts & Checksums** | Manifests [mule-hybrid-v1.manifest.json](file:///d:/work/prahari-Guard/ai/artifacts/manifests/mule-hybrid-v1.manifest.json), [mule-xgb-tabular-v1.manifest.json](file:///d:/work/prahari-Guard/ai/artifacts/manifests/mule-xgb-tabular-v1.manifest.json) |

---

## Model Card 3: `hetero_graph_encoder` (`graphsage-v1` vs `gat-v1`)

| Field | Value |
| --- | --- |
| **Architecture & Snapshot** | 2-layer `HeteroGraphSAGE` & `HeteroGAT` over PyTorch Geometric `HeteroData` (`ACCOUNT`, `DEVICE`, `MOBILE_IDENTIFIER`, `INSTITUTION`), bounded strictly by `cutoff_ts` |
| **Benchmark Results (n=109)** | `HeteroGraphSAGE`: PR-AUC `1.0000`, F1 `1.0000`, Brier `0.00003`, `1.70 s` train, `479.6 MB` peak RSS, `10.3 ms` extract. `HeteroGAT`: PR-AUC `1.0000`, F1 `0.9474`, `3.30 s` train, `491.9 MB` peak RSS. |
| **Deployment Role** | Periodic embedding generator feeding `A5_mule_xgb_plus_graphsage`; **never** executed synchronously in real-time payment scoring. |

---

## Model Card 4: `risk_fusion` (`fusion-v1`)

| Field | Value |
| --- | --- |
| **Module & Strategy** | [risk_fusion.py](file:///d:/work/prahari-Guard/ai/fusion/risk_fusion.py) — Calibrated weighted combination (`0.55` payer + `0.45` beneficiary) with `max_risk`/`noisy_or` comparison modes, explicit `STALE`/`UNAVAILABLE`/`FALLBACK_USED` attenuation, and consortium/revoked-mobile floor (`0.95`–`0.97`). |
| **Boundary** | Sets `policy_evaluation_required=True`; delegates `STEP_UP` / `DELAY` / `TRUSTED_CONFIRM` / `HOLD_FOR_REVIEW` / `DECLINE` exclusively to Part 1 Policy DSL ([default_v1.yaml](file:///d:/work/prahari-Guard/backend/config/policy/default_v1.yaml)). |
| **Missing-Signal Guarantee** | Missing beneficiary scores never coerce to `0.0` with `AVAILABLE` status; confidence drops to `MEDIUM` or `DEGRADED` and `missing_signals` lists `beneficiary:UNAVAILABLE`. |
