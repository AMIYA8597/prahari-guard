# PRAHARI Part 2 — AI & ML Verification Strategy

## 1. Test Pyramid (`ai/tests/`)

| Suite Directory | Test Module(s) | Scope & Core Guarantees |
| --- | --- | --- |
| `tests/unit/` | `test_reproducibility.py`, `test_data_ingestion.py`, `test_scamworld.py`, `test_features.py`, `test_payer_model.py`, `test_mule_model.py`, `test_explainability_and_monitoring.py`, `test_inference_review_fixes.py` (recall ties, zero-FPR operating point, bounded latency tracker, categorical PSI) | Deterministic seeding, strict Pydantic schemas, dataset ingestion provenance, ScamWorld typologies/hard negatives, offline vs online `InMemoryFeatureStore` parity, SHAP bounds, non-causal explanations, PSI/KS/calibration/concept drift (`LABELS_UNAVAILABLE` handling), Evidently export |
| `tests/leakage/` | `test_feature_leakage.py` | Truncation invariance proving future transactions/edges/labels never leak into historical feature rows or `fs-2`/`mule-v1` feature column lists |
| `tests/evaluation/` | `test_calibration.py` | Isotonic/sigmoid calibration persistence & SHA-256 verification, Brier/ECE checks, chronological temporal split ordering |
| `tests/graph/` | `test_hetero_graph_and_gnn.py` | `HeteroData` `cutoff_ts` edge isolation, isolated nodes, `HeteroGraphSAGE` & `HeteroGAT` training parity, and `A3`–`A6` hybrid ablation ladder |
| `tests/inference/` | `test_fusion_and_inference.py`, `test_artifact_integrity.py`, `test_portable_artifacts.py`, `test_registry_gates.py` | `RiskFusionService` missing/stale/revoked handling, ONNX `LocalPayerRiskProvider` `< 100ms` latency & `FALLBACK_USED` safety, Part 1 `PayerRiskModel` adapter compatibility, `LocalModelRegistry` lifecycle gates & atomic rollback |
| `tests/rag/` | `test_rag_pipeline.py` | 7-class regulatory authority classification, `[DRAFT — NON-BINDING]` enforcement, unapproved & cross-tenant exclusion pre-scoring, prompt-injection quarantine, `Hit@k`/`MRR`/citation checks |
| `tests/investigator/` | `test_langgraph_investigator.py` | Compiled LangGraph `StateGraph`, Part 1 `EvidenceBundle` -> `CreateDraftCmd` & `validate_draft_claims`, Hindi/Bengali verbatim INR preservation, gold investigator suite |
| `tests/security/` | `test_investigator_security.py`, `test_investigator_grounding.py`, `test_logging_isolation.py` | Untrusted-data delimiter isolation, fail-closed grounding (uncited/fabricated `EV:` ids, unbacked rupee figures in any notation), LLM fallback to the deterministic draft, tool-budget gaps, importing `ai` leaves the backend's structlog redaction config intact, read-only allowlist (`ToolPermissionError` on freeze/hold/STR writes), cross-tenant `404` (`TenantNotFoundError`), prompt injection & write refusal, hallucinated `EV:` & numeric alteration checks |
| `tests/integration/` | `test_e2e_workflows.py`, `test_backend_bridge.py` | End-to-end verification of Workflow A (Payer ONNX/SHAP/Fusion), Workflow B (Mule+HeteroData+GraphSAGE), and Workflow C (LangGraph Investigator + Part 1 draft validation) |

## 2. Static Analysis & Cross-Layer Compatibility

- **AI Package (`ai/`):** `ruff check .`, `ruff format --check .`, `mypy .` (strict mode across all `ai/` modules & tests), and `pytest -v`.
- **Part 1 Backend (`backend/`):** `uv run poe check` (`ruff`, `mypy --strict src`, and the default unit/property suite: 343 passed on 2026-12-13).
