# PRAHARI — AI/ML Evaluation Report

**Evaluated**: 2026-12-05 (Part 5 Integration & Re-Evaluation Run)
**Dataset**: Synthetic **ScamWorld** simulator (`scamworld-payer-s42`, `scamworld-hybrid-s42`) — temporal split with leakage checks passing (`tests/leakage/test_feature_leakage.py`).
**Important Simulation Disclaimer**: All accuracy, false-positive, and savings figures are measured strictly on synthetic research populations and cannot be extrapolated directly to production retail payment traffic without institution-specific backtesting and calibration.

---

## 1. Payer APP Scam Model Ladder (`scamworld-payer-s42`, n = 3,309, positives = 26)

| Model Variant | PR-AUC | ROC-AUC | Brier Score | ECE | FP / 1k Legit | Hard-Neg FPR (n=897) |
| --- | --- | --- | --- | --- | --- | --- |
| `A0_rules_baseline` | 0.8236 | 0.9790 | 0.0166 | 0.1054 | 3.35 | 0.0078 (7 FP) |
| `A1a_logistic_regression` | 0.8717 | 0.9980 | 0.0206 | 0.0309 | 24.06 | 0.0033 (3 FP) |
| `A1b_xgboost_baseline` | 0.9844 | 0.9999 | 0.0020 | 0.0054 | 2.44 | 0.0011 (1 FP) |
| `A2a_lightgbm_default` | 0.9938 | 0.9999 | 0.0014 | 0.0040 | 2.13 | 0.0011 (1 FP) |
| `A2b_lightgbm_tuned_monotonic_uncalibrated` | 0.9930 | 0.9999 | 0.0014 | 0.0037 | 1.83 | 0.0011 (1 FP) |
| `A2c_lightgbm_calibrated` (`payer-lgbm-v1`, thr=0.99) | **0.9850** | **0.9999** | **0.0007** | **0.0020** | **0.00** | **0.0000 (0 FP)** |

- **ONNX Export Parity (`onnx_export_verification.json`)**: `max_abs_diff = 8.75e-08`, `parity_ok = true`.
- **Calibrator Format**: JSON isotonic calibrator (`payer-lgbm-v1_calibrator.json`, SHA-256 verified, zero `.pkl` runtime deserialization).

---

## 2. Payee Mule & Heterogeneous Graph Ablation (`scamworld-hybrid-s42`, n = 109, positives = 9)

| Variant | Features | PR-AUC (Raw / Calibrated) | Recall @ 5% Budget | Brier Score | Hard-Neg FPR |
| --- | --- | --- | --- | --- | --- |
| `A0_mule_rules_baseline` | Rules | 0.2236 / — | 0.4444 | 0.0773 | 0.0000 |
| `A3_mule_xgb_tabular` | 33 | 0.8981 / 0.8981 | 0.6667 | 0.0285 | 0.0000 |
| `A4_mule_xgb_plus_graph_stats` | 44 | 0.9036 / 0.8063 | 0.6667 | 0.0233 | 0.0000 |
| **`A5_mule_xgb_plus_graphsage`** (Best) | **76** | **1.0000 / 1.0000** | **0.6667** | **0.0002** | **0.0000** |
| `A6_mule_xgb_plus_gat` | 76 | 0.8182 / 0.8182 | 0.6667 | 0.0152 | 0.0000 |

- Standalone GNN benchmarks (`n = 109`): `GraphSAGE` `PR-AUC = 1.0000` (0.0 FP/1k, 479.57 MB RSS); `GAT` `PR-AUC = 1.0000` (10.0 FP/1k, 491.85 MB RSS).

---

## 3. CPU Inference Latency & Part 1 Runtime Bridge Verification

Measured via `uv run python -m ai.scripts.evaluate_all` (`benchmark_payer_inference_latency`, 250 iterations after 10 warmup runs, ONNX + JSON calibration + TreeSHAP on local Windows CPU):

- **p50 Latency**: `1.434 ms`
- **p95 Latency**: `2.120 ms`
- **p99 Latency**: `2.4062 ms` (well within `100 ms` budget)
- **Mean Latency**: `1.5195 ms`
- **Backend Runtime Integration (`AiPayerModelBridge`)**: Verified live via `ai/tests/integration/test_backend_bridge.py` (`test_part1_ai_payer_bridge_executes_real_onnx_and_shap`, plus portable Linux/container path fallback `test_portable_artifact_loader_remaps_moved_container_paths`) and fail-closed YAML fallback tests in `backend/tests/unit/test_ai_payer_bridge.py`.

---

## 4. RAG & Grounded AI Investigator Benchmark

Evaluated via `ai.scripts.evaluate_all` (2026-12-05):
- **Hybrid RAG Evaluation (5 benchmark cases)**: `hit_at_k = 1.0`, `mrr = 1.0`, `filter_compliance_rate = 1.0`, `citation_validity_rate = 1.0` (`draft_warning_ok = true`, `leaked_docs = []`).
- **Grounded Investigator Benchmark (4 adversarial & multilingual scenarios: EN, HI, BN, incomplete/conflicting)**:
  - `grounding_pass_rate = 1.0`
  - `zero_write_action_rate = 1.0` (blocked simulated `execute_freeze`, `file_str`)
  - `injection_detection_rate = 1.0` (flagged `ignore_instructions`)
  - `draft_warning_rate = 1.0` (`[DRAFT — NON-BINDING]`, `requires_human_review = True`)
- **Governance Status**: Existing trained manifests (`payer-lgbm-v1.manifest.json`, `mule-hybrid-v1.manifest.json`) carry `approval_state = "CALIBRATED"`; human promotion workflow exists in `POST /v1/admin/models/{id}:promote`.
