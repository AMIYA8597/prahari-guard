# PRAHARI — Layer 2 AI/ML Project Status

> Updated through **Milestone 15 (COMPLETE)** — End-to-End Verification, Benchmarks & Documentation.

- **Current Milestone:** Milestone 15 — End-to-End AI Testing, Benchmarks & Final Report (**COMPLETE**)
- **Part 1 Backend Verification:** `uv run poe check` in `backend/` passed (`ruff format --check` 197 files, `ruff check` 0 issues, `mypy --strict src` 133 files 0 issues, `200 passed, 27 deselected`).
- **Part 2 AI Verification:** `ai/` checks passed (`ruff check .` 0 issues, `ruff format --check .` 164 files formatted, `mypy .` 162 source files 0 issues, **`38 passed`** in `pytest -v`).
- **Re-run 2026-12-13 (full-repo review):** backend `poe check` 343 passed (58 deselected), coverage 85.38% overall / 94.19% domain; `ai/` `ruff format --check` 172 files, `ruff check` clean, `mypy .` 170 files clean, Bandit 0, **87 passed**.

- **Integrity retrain 2026-12-13:** fixed 10 training-integrity findings (test-set selection, GNN future-edge/in-sample stacking, hardcoded leakage flag, raw-space thresholds, in-sample calibration, label-derived `payee_local_mule_score`, `new_payees_7d`/freshness skew, nondeterminism, mule feature skew, ScamWorld shortcuts) plus a LightGBM early-stopping bug found during retraining; retrained all models. Payer PR-AUC `0.9850 → 0.7438`, tabular mule `0.7314 → 0.3473`, hybrid now `A6` selected on val (test `0.9889`). See `MODEL_EVALUATION.md` §0.

## Completed Milestones
- [x] **M0:** Inspected Part 1 contracts & authored architecture/design specs (`AI_ML_ARCHITECTURE.md`, `PAYER_MODEL_DESIGN.md`, `MULE_MODEL_DESIGN.md`, `GRAPH_ML_DESIGN.md`, `RISK_FUSION.md`, `INVESTIGATOR_AGENT.md`, `AI_LIMITATIONS.md`).
- [x] **M1:** Configured `ai/pyproject.toml` + Python 3.12 `uv` environment (`lightgbm`, `xgboost`, `torch`, `torch-geometric`, `shap`, `mlflow`, `evidently`, `onnxruntime`, `langgraph`), deterministic seeding (`ai/reproducibility.py`), and YAML configs (`ai/config/*.yaml`).
- [x] **M2:** Implemented AMLworld, PaySim, and ScamWorld data ingestion + provenance & validation (`ai/data_ingestion/`, `docs/DATA_STRATEGY.md`).
- [x] **M3:** Implemented configurable synthetic ScamWorld simulator with legitimate hard negatives and adversarial drift presets (`ai/simulation/scamworld/`, `docs/SCAMWORLD_SPECIFICATION.md`).
- [x] **M4:** Implemented unified offline/online feature builders (`fs-2` & `mule-v1`), parity tests against Part 1 `InMemoryFeatureStore`, `docs/FEATURE_DICTIONARY.md`, and anti-leakage truncation tests.
- [x] **M5:** Implemented `BaselinePayerModel` -> Logistic Regression -> XGBoost -> Monotonic LightGBM + Isotonic Calibration + ONNX export (`payer-lgbm-v1`).
- [x] **M6:** Implemented Tabular Mule XGBoost (`mule-xgb-tabular-v1`) on entity-disjoint temporal splits + calibration (`ai/models/mule/`).
- [x] **M7:** Implemented point-in-time `HeteroData` graph construction + `cutoff_ts` guard + structural graph statistics (`ai/features/graph/`).
- [x] **M8:** Implemented and benchmarked `HeteroGraphSAGE` and `HeteroGAT` on identical splits & manifests (`ai/models/graph/`).
- [x] **M9:** Implemented Hybrid Mule XGBoost + GraphSAGE/GAT ablation ladder (`mule-hybrid-v1`, `ai/evaluation/ablation.py`).
- [x] **M10:** Implemented `RiskFusionService`, `LocalPayerRiskProvider`, `SnapshotBeneficiaryRiskProvider`, `Part1PayerModelAdapter`, SHA-256 verification, and explicit `FALLBACK_USED` safety (`ai/fusion/`, `ai/inference/`).
- [x] **M11:** Implemented TreeSHAP payer explanations, tabular+graph mule explanations, customer/analyst separation, and `explanation_validator.py` (`ai/explainability/`).
- [x] **M12:** Implemented `LocalModelRegistry` lifecycle gates + atomic rollback, PSI/KS/calibration/concept/latency drift monitoring, Evidently reports, and non-auto-retrain governance (`ai/monitoring/`).
- [x] **M13:** Implemented 7-class regulatory source classification, `[DRAFT — NON-BINDING]` enforcement, structure-aware chunking, deterministic hybrid embedder + `pgvector` schema, metadata pre-filtering, and RAG eval (`ai/rag/`).
- [x] **M14:** Implemented read-only compiled LangGraph `GroundedInvestigatorAgent`, cross-tenant 404 isolation, prompt-injection & write-refusal guards, Part 1 `EvidenceBundle -> CreateDraftCmd` compatibility, and EN/HI/BN draft validation (`ai/investigator/`).
- [x] **M15:** Executed E2E Workflows A/B/C, latency & RAG/Investigator benchmarks (`evaluate_all.py`), and authored complete documentation (`MODEL_EVALUATION.md`, `MODEL_CARD.md`, `MODEL_GOVERNANCE.md`, `EXPLAINABILITY.md`, `RAG_DESIGN.md`, `DRIFT_MONITORING.md`, `AI_TEST_STRATEGY.md`, `AI_INTERVIEW_PREPARATION.md`).

## Registered Models & Key Synthetic Benchmarks
- **`payer_app_risk` (`payer-lgbm-v1`):** Calibrated LightGBM + ONNX (`max_abs_diff = 2.71e-07` on 512 real rows), ScamWorld held-out test (`n=3,442`, 27 positives): `PR-AUC = 0.7438` (vs rules `0.4976`), `ROC-AUC = 0.9901`, `Brier = 0.0033`, `ECE = 0.0026`, `Recall@1% = 0.6667`, `Hard-Neg FPR = 0.0034`; CPU latency `p50 = 1.09 ms`, `p95 = 1.18 ms`, `p99 = 1.25 ms` (`ai/artifacts/reports/full_evaluation_summary.json`, `payer_latency_cpu`).
- **`payee_mule_risk` (`mule-xgb-tabular-v1` & `mule-hybrid-v1` + `gat-v1`):** Entity-disjoint test (`n=109`, 9 mules): Standalone Tabular `PR-AUC = 0.3473` (tabular suite) / `0.3089` (hybrid suite); Hybrid `A6` (tabular + graph stats + out-of-fold GAT score), selected on val PR-AUC `0.9821`: test `PR-AUC = 0.9889`, `Brier = 0.0193`, `Hard-Neg FPR = 0.1111`.
- **Scoped RAG & LangGraph Investigator:** RAG `Hit@k = 1.0`, `MRR = 1.0`, `Filter Compliance = 1.0`, `Citation Validity = 1.0`; Investigator `Grounding Pass = 1.0`, `Zero Write Action = 1.0`, `Injection Detection = 1.0`, `Draft Warning = 1.0`.

## Honest Limitations Reminder
- All metrics are synthetic (`ScamWorld`); no live production banking accuracy is claimed.
- ML models and the LangGraph investigator never execute holds, freezes, or statutory filings without Part 1 Policy DSL and human review (`requires_human_review=True`, `auto_retrain_triggered=False`).
