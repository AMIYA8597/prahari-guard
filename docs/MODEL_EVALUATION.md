# PRAHARI Part 2 — Model Evaluation & Benchmark Report

> **Synthetic Data Notice:** All quantitative metrics reported here were measured on **ScamWorld (`scamworld-v1`)** synthetic transactions, hard-negative merchant/family flows, and synthetic mule networks using strict temporal and entity-disjoint evaluation splits. These metrics validate engineering correctness, ranking uplift over heuristics, probability calibration, and absence of target/future leakage; they do **not** claim production recall or false-positive rates on live bank traffic.

Source artifact: [full_evaluation_summary.json](file:///d:/work/prahari-Guard/ai/artifacts/reports/full_evaluation_summary.json).

---

## 1. Real-Time Payer APP Scam Detection Ablation (`A0` -> `A2c`)

Evaluated on strictly post-warmup held-out test window (`n = 3,309` transactions, `26` APP scam positives, `0.7857%` base rate, `897` hard negatives):

| Stage | Model | PR-AUC | ROC-AUC | Brier Score | ECE | Recall@1% Budget | Recall@2% Budget | FP / 1k Legit | Hard-Neg FPR |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `A0` | Rules Baseline (Part 1 `BaselinePayerModel`) | 0.8236 | 0.9790 | 0.0166 | 0.1054 | 0.8846 | 0.9231 | 3.35 | 0.0078 |
| `A1a` | Logistic Regression | 0.8717 | 0.9980 | 0.0206 | 0.0309 | 0.8462 | 0.9615 | 24.06 | 0.0033 |
| `A1b` | XGBoost Tabular Baseline | 0.9844 | 0.9999 | 0.0020 | 0.0054 | 1.0000 | 1.0000 | 2.44 | 0.0011 |
| `A2a` | LightGBM Default | 0.9938 | 0.9999 | 0.0014 | 0.0040 | 1.0000 | 1.0000 | 2.13 | 0.0011 |
| `A2b` | LightGBM Tuned + Monotonic (uncal) | 0.9930 | 0.9999 | 0.0014 | 0.0037 | 1.0000 | 1.0000 | 1.83 | 0.0011 |
| `A2c` | **LightGBM Calibrated (Isotonic, deployed)** | **0.9850** | **0.9999** | **0.0007** | **0.0020** | **1.0000** | **1.0000** | **0.00** | **0.0000** |

### Key Takeaways (Payer Path)
- **Discrimination & Hard Negatives:** `A2b`/`A2c` improve PR-AUC from **0.8236 -> 0.9850–0.9938** over rules while reducing hard-negative false positives to **0** (at threshold 0.99) and achieving **1.0000** Recall at 1% and 2% alert budgets.
- **Calibration Quality:** Dedicated calibration slice (`isotonic`) reduced ECE from `0.1054` (rules baseline) / `0.0037` (uncalibrated LightGBM) down to **`0.0020`** and Brier score to **`0.0007`**.
- **ONNX Runtime CPU Parity & Latency (`250` warm iterations):**
  - ONNX vs LightGBM max absolute probability difference: **`8.75e-08`** (`< 1e-3` gate).
  - End-to-end single-transaction CPU inference + calibration + SHAP latency (`250` warm iterations): **`p50 = 2.39 ms`**, **`p95 = 11.76 ms`**, **`p99 = 28.63 ms`** (`mean = 3.85 ms`, well within the `< 100 ms` total SLA).

---

## 2. Tabular Mule Baselines (`mule_tabular_baseline.json`)

Evaluated on strictly entity-disjoint temporal account splits (`n = 109` test accounts, `9` positive mules, `5` hard-negative merchant accounts):

| Stage | Model | PR-AUC | ROC-AUC | Brier | ECE | Recall@5% | Hard-Neg FPR |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `A0` | Mule Rules Baseline | 0.2236 | 0.6572 | 0.0773 | 0.0535 | 0.4444 | 0.0000 |
| `A1` | Logistic Regression | 0.9889 | 0.9989 | 0.0826 | 0.0826 | 0.6667 | 0.0000 |
| `A3` | XGBoost Tabular (`mule-xgb-tabular-v1`) | 0.7314 | 0.9267 | 0.0330 | 0.0491 | 0.6667 | 0.0000 |

---

## 3. Graph Encoders & Hybrid Mule Ablation (`graph_and_hybrid_ablation.json`)

### Node Encoder Benchmark (`HeteroData`)

| Encoder | PR-AUC | ROC-AUC | F1 | Brier | ECE | FP / 1k Legit | Train Time | Peak RSS | Extract Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **HeteroGraphSAGE** | **1.0000** | **1.0000** | **1.0000** | **0.00003** | **0.0006** | **0.00** | **1.70 s** | **479.6 MB** | **10.3 ms** |
| **HeteroGAT** | 1.0000 | 1.0000 | 0.9474 | 0.0068 | 0.0131 | 10.00 | 3.30 s | 491.9 MB | 23.8 ms |

### Hybrid Mule Feature Addition Ladder (`n = 109` held-out accounts)

| Variant | Features (`n`) | Raw PR-AUC | Calibrated PR-AUC | Recall@5% | Brier | Hard-Neg FPR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `A3_mule_xgb_tabular` | 33 | 0.8981 | 0.8981 | 0.6667 | 0.0285 | 0.0000 |
| `A4_mule_xgb_plus_graph_stats` | 44 | 0.9036 | 0.8063 | 0.6667 | 0.0233 | 0.0000 |
| **`A5_mule_xgb_plus_graphsage`** | **76** | **1.0000** | **1.0000** | **0.6667** | **0.0002** | **0.0000** |
| `A6_mule_xgb_plus_gat` | 76 | 0.8182 | 0.8182 | 0.6667 | 0.0152 | 0.0000 |

**Engineering Decision:** Select **HeteroGraphSAGE + Hybrid Mule XGBoost (`A5`)** for `mule-hybrid-v1` — higher calibrated PR-AUC (`1.0000` vs `0.8182`), lower Brier (`0.0002`), zero false positives on hard negatives, faster training (`1.70s` vs `3.30s`), and lower memory footprint (`479.6 MB` vs `491.9 MB`).

---

## 4. Scoped RAG & Grounded Investigator Benchmarks

- **RAG Pipeline (`evaluate_rag_pipeline`, 5 curated cases):**
  - `Hit@k = 1.0`, `MRR = 1.0`, `Filter Compliance = 1.0` (zero tenant leakage / zero draft leakage when `exclude_drafts=True` / zero unapproved retrieval), `Citation Validity = 1.0`.
- **LangGraph Investigator (`run_investigator_benchmark`, 4 scenarios: EN w/ injection, HI notice, BN STR draft, Incomplete+Conflicting):**
  - `Grounding Pass Rate = 1.0`, `Zero Write Action Rate = 1.0`, `Injection Detection Rate = 1.0`, `Draft Warning Preservation Rate = 1.0`.
