# PRAHARI Part 2 — Model Evaluation & Benchmark Report

> **Synthetic Data Notice:** All metrics were measured on **ScamWorld `scamworld-v1.1.0`** synthetic data using strict temporal (payer) and entity-disjoint, per-split-cutoff (mule) splits. They validate engineering correctness, ranking uplift over heuristics, calibration and the absence of target/future leakage. They do **not** claim production recall or false-positive rates on live bank traffic.

Source artifacts: [full_evaluation_summary.json](../ai/artifacts/reports/full_evaluation_summary.json), [payer_baseline_ladder.json](../ai/artifacts/reports/payer_baseline_ladder.json), [mule_tabular_baseline.json](../ai/artifacts/reports/mule_tabular_baseline.json), [graph_and_hybrid_ablation.json](../ai/artifacts/reports/graph_and_hybrid_ablation.json), [onnx_export_verification.json](../ai/artifacts/reports/onnx_export_verification.json).

## 0. 2026-12-13 integrity retrain — why the numbers dropped

The previous numbers (PR-AUC up to 1.0000) came from pipelines with leakage and selection flaws. All of them have been fixed, the models retrained, and every number below re-measured:

| Finding | Fix |
| --- | --- |
| `payee_local_mule_score` was `0.85`/`0.55` from the payee's investigation label | Now the Layer-1 `BaselineMuleModel` score of the payee's `MuleFeatureVector` as of its last transaction (what serving reads from `mule_scores`); label-free |
| `new_payees_7d` counted payees *paid* in 7 d; serving counts payees *first paid* in 7 d | Uses the serving definition (checked against the backend store) |
| `beneficiary_risk_freshness_hours` was set in training and always `None` at serving | `None` in training too |
| Hybrid variant chosen by **test** PR-AUC | Chosen by validation PR-AUC; test is scored once, after selection |
| GNNs trained on one full-horizon graph; embeddings of train rows were in-sample | One graph per split cutoff; GNNs trained on the train-cutoff graph; train rows get out-of-fold GNN scores |
| Hybrid thresholds chosen on raw scores but applied to calibrated scores | Chosen on calibrated validation scores |
| Calibrator chosen and ECE reported in-sample (isotonic ECE ≈ 1e-17) | Chosen by out-of-fold Brier on `cal`; Brier/ECE reported on `val` |
| `leakage_checks_passed=True` hardcoded | Computed (label-named columns, split ordering, entity disjointness, truncation invariance on label-scrubbed data, graph cutoffs, OOF); the registry refuses failing manifests |
| Mule vector definitions differed from backend `MuleFeatureVector` | Shared fields computed by the backend-identical `serving_parity.py` |
| ScamWorld shortcuts (mule-only shared entities, no mule background activity, no legit dormancy, stale `opened_at`) | Removed (`scamworld-v1.1.0`, see `SCAMWORLD_SPECIFICATION.md`) |
| *(found during retrain)* LightGBM early-stopped on `binary_logloss`, which `scale_pos_weight` worsens from round 1 → training stopped at **iteration 1** | Early stopping on `average_precision` only |
| Thresholds: quantile cut ignored ties; rounding to 4 dp | Tie-aware, full precision; an unattainable cap is reported as such |

---

## 1. Real-Time Payer APP Scam Detection Ablation (`A0` → `A2c`)

Held-out test window: `n = 3,442` transactions, `27` APP-scam positives (`0.78%`), `890` hard negatives.

| Stage | Model | PR-AUC | ROC-AUC | Brier | ECE | Recall@1% | Recall@2% | FP / 1k Legit | Hard-Neg FPR |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `A0` | Rules (Part 1 `BaselinePayerModel`) | 0.4976 | 0.9196 | 0.0165 | 0.0935 | 0.6296 | 0.7037 | 4.69 | 0.0157 |
| `A1a` | Logistic Regression | 0.8004 | 0.9956 | 0.0611 | 0.0950 | 0.8519 | 0.9259 | 85.80 | 0.0247 |
| `A1b` | XGBoost | 0.7505 | 0.9910 | 0.0074 | 0.0168 | 0.7037 | 0.7778 | 6.15 | 0.0090 |
| `A2a` | LightGBM default | 0.8119 | 0.9918 | 0.0052 | 0.0103 | 0.7407 | 0.8889 | 4.69 | 0.0090 |
| `A2b` | LightGBM tuned + monotonic (uncal) | 0.7438 | 0.9901 | 0.0058 | 0.0096 | 0.6667 | 0.8148 | 4.39 | 0.0079 |
| `A2c` | **LightGBM calibrated (sigmoid, deployed)** | **0.7438** | **0.9901** | **0.0033** | **0.0026** | **0.6667** | **0.8148** | **0.88** | **0.0034** |

`FP / 1k` and hard-negative FPR for `A2c` are at the validation-chosen operating threshold `0.4705` (others at 0.5).

**Before → after (`A2c`):** PR-AUC `0.9850 → 0.7438`, Recall@1% `1.0000 → 0.6667`, Brier `0.0007 → 0.0033`, FP/1k `0.00 → 0.88`. Rules `A0` PR-AUC `0.8236 → 0.4976` (the rules also consumed the label-derived payee score).

**Takeaways (honest):**
- Learned models still beat the rules baseline clearly (`0.50 → 0.74–0.81` PR-AUC).
- The tuned monotonic candidate won on **validation** PR-AUC but tests below the default LightGBM (`0.7438` vs `0.8119`). It stays selected, because switching on test evidence would re-introduce the selection bias this retrain removed. With 27 test positives the gap is within noise.
- **Calibration:** sigmoid was chosen by out-of-fold Brier on `cal` (`0.0063` vs isotonic `0.0067`). On the unseen `val` split: Brier `0.0122 → 0.0034`, ECE `0.0238 → 0.0074` (uncalibrated → calibrated).
- **ONNX:** max |ONNX − LightGBM| `2.71e-07` on 512 real feature rows (all with missing values) and `8.05e-08` on 32 random rows (tolerance `1e-4`).
- **Latency (250 warm iterations, CPU, ONNX + calibration + SHAP):** `p50 1.09 ms`, `p95 1.18 ms`, `p99 1.25 ms` (before: `1.43 / 2.12 / 2.41 ms`; same code path, different run).

---

## 2. Tabular Mule Baselines (`mule_tabular_baseline.json`)

Entity-disjoint test: `n = 109` accounts, `9` mules, `9` hard negatives.

| Stage | Model | PR-AUC | ROC-AUC | Brier | ECE | Recall@5% | Hard-Neg FPR |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `A0` | Mule rules baseline | 0.3051 | 0.6761 | 0.0734 | 0.0453 | 0.4444 | 0.0000 |
| `A1` | Logistic Regression | 0.9094 | 0.9911 | 0.0677 | 0.1184 | 0.5556 | 0.1111 |
| `A3` | XGBoost tabular (`mule-xgb-tabular-v1`) | 0.3473 | 0.8372 | 0.1103 | 0.1049 | 0.6667 | 0.0000 |

**Before → after (`A3`):** PR-AUC `0.7314 → 0.3473`. The isotonic calibrator's reported ECE goes from `1.2e-17` (in-sample) to `0.1038` (on `val`). The validation alert-budget and low-FP caps are **not attainable**: the top tied group of isotonic scores already exceeds them, and the manifest rationale says so. With 9 positives the PR-AUC confidence interval is very wide. Logistic regression beating XGBoost here is a small-sample result, not a general claim.

---

## 3. Graph Encoders & Hybrid Mule Ablation (`graph_and_hybrid_ablation.json`)

GNNs trained on the train-cutoff graph (2026-11-19), 35 fixed epochs, 5 out-of-fold folds; test scores from the full-train encoder on the test-cutoff graph.

### Standalone node encoders (test, `n = 109`, 9 positives)

| Encoder | PR-AUC | ROC-AUC | F1 @0.5 | Brier | ECE | FP / 1k | Train | Peak RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| HeteroGraphSAGE | 1.0000 | 1.0000 | 1.0000 | 0.0009 | 0.0058 | 0.0 | 1.15 s | 461.7 MB |
| HeteroGAT | 1.0000 | 1.0000 | 0.8182 | 0.0250 | 0.0583 | 40.0 | 2.50 s | 473.7 MB |

A perfect ranking on 9 positives is not evidence of production-grade separation. In ScamWorld, mule typologies route money to other mules, so mule-to-mule transfer edges remain a strong structural signal. The leakage checks (cutoff, OOF, truncation invariance) pass.

### Hybrid ladder — selected on validation

| Variant | Features | **Val PR-AUC (selection)** | Test raw PR-AUC | Test cal. PR-AUC | Test Brier | Test ECE | Threshold | Precision / Recall @thr | Hard-Neg FPR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `A3` tabular | 33 | 0.5107 | 0.3089 | 0.3049 | 0.1323 | 0.1220 | 1.0000 | 0.37 / 0.78 | 0.0000 |
| `A4` + graph stats | 44 | 0.6020 | 0.6506 | 0.6506 | 0.0469 | 0.0841 | 0.1809 | 0.47 / 0.89 | 0.1111 |
| `A5` + GraphSAGE score | 45 | 0.8524 | 0.7599 | 0.5446 | 0.0444 | 0.0196 | 0.8000 | 0.63 / 0.56 | 0.1111 |
| **`A6` + GAT score (selected)** | **45** | **0.9821** | **0.9889** | **0.9889** | **0.0193** | **0.0765** | **0.1922** | **0.69 / 1.00** | **0.1111** |

**Before → after:** previously `A5` (GraphSAGE embeddings) was picked by **test** PR-AUC `1.0000`. Now `A6` (GAT score) is picked by validation PR-AUC `0.9821`. Its test PR-AUC is `0.9889`, its calibrated Brier on `val` is `0.0236`, and its ECE on `val` is `0.0663`. The earlier calibrated hybrid ECE of `0.0` was in-sample. Graph features clearly add value over tabular-only (`A3 0.31 → A4 0.65 → A6 0.99` on test). The price is a hard-negative FPR of `0.11` (1 of 9 hard-negative accounts) at the chosen thresholds.

---

## 4. Scoped RAG & Grounded Investigator Benchmarks

- **RAG (`evaluate_rag_pipeline`, 5 cases):** `Hit@k = 1.0`, `MRR = 1.0`, `Filter Compliance = 1.0`, `Citation Validity = 1.0`.
- **LangGraph Investigator (`run_investigator_benchmark`, 4 scenarios):** `Grounding Pass Rate = 1.0`, `Zero Write Action Rate = 1.0`, `Injection Detection Rate = 1.0`, `Draft Warning Preservation Rate = 1.0`.
