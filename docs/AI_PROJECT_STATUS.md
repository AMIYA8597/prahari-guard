# PRAHARI — Layer 2 AI/ML Project Status

> Updated through **Milestone 15 (COMPLETE)** — End-to-End Verification, Benchmarks & Documentation.

- **Current Milestone:** Milestone 15 — End-to-End AI Testing, Benchmarks & Final Report (**COMPLETE**)
- **Part 1 Backend Verification:** `uv run poe check` in `backend/` passed (`ruff format --check` 197 files, `ruff check` 0 issues, `mypy --strict src` 133 files 0 issues, `200 passed, 27 deselected`).
- **Part 2 AI Verification:** `ai/` checks passed (`ruff check .` 0 issues, `ruff format --check .` 164 files formatted, `mypy .` 162 source files 0 issues, **`38 passed`** in `pytest -v`).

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
- **`payer_app_risk` (`payer-lgbm-v1`):** Calibrated LightGBM + ONNX (`max_abs_diff = 8.75e-08`), ScamWorld held-out test (`n=3,309`): `PR-AUC = 0.9850` (vs rules `0.8236`), `ROC-AUC = 0.9999`, `Brier = 0.0007`, `ECE = 0.0020`, `Recall@1% = 1.0000`, `Hard-Neg FPR = 0.0000`; CPU latency `p50 = 2.39 ms`, `p95 = 11.76 ms`, `p99 = 28.63 ms`.
- **`payee_mule_risk` (`mule-xgb-tabular-v1` & `mule-hybrid-v1` + `graphsage-v1`):** Entity-disjoint test (`n=109`): Standalone Tabular `PR-AUC = 0.7314` (tabular suite) / `0.8981` (hybrid suite); Hybrid `GraphSAGE + XGBoost` (`A5`) `PR-AUC = 1.0000`, `Brier = 0.0002`, `Hard-Neg FPR = 0.0000`.
- **Scoped RAG & LangGraph Investigator:** RAG `Hit@k = 1.0`, `MRR = 1.0`, `Filter Compliance = 1.0`, `Citation Validity = 1.0`; Investigator `Grounding Pass = 1.0`, `Zero Write Action = 1.0`, `Injection Detection = 1.0`, `Draft Warning = 1.0`.

## Honest Limitations Reminder
- All metrics are synthetic (`ScamWorld`); no live production banking accuracy is claimed.
- ML models and the LangGraph investigator never execute holds, freezes, or statutory filings without Part 1 Policy DSL and human review (`requires_human_review=True`, `auto_retrain_triggered=False`).
