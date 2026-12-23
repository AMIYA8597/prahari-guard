# PRAHARI Model Governance & Lifecycle Policy

## 1. Lifecycle State Machine

Every AI model and calibrator artifact in PRAHARI (`ai/schemas/model_schema.py`, `ai/inference/registry.py`) follows an immutable eight-state lifecycle:

```
EXPERIMENT -> TRAINED -> VALIDATED -> CALIBRATED -> STAGING -> APPROVED -> DEPLOYED -> RETIRED
```

No artifact may jump directly from `TRAINED` to `DEPLOYED` without satisfying mandatory governance gates enforced programmatically in `LocalModelRegistry.promote(...)`.

## 2. Mandatory Promotion Gates (`APPROVED` / `DEPLOYED`)

Before any version is promoted to `APPROVED` or `DEPLOYED`:
1. **Leakage Verification (`leakage_checks_passed == True`):** Point-in-time feature cutoffs, entity-disjoint mule splits, and exclusion of post-event/target columns verified.
2. **Evaluation Metrics Present:** Complete imbalanced test metrics (PR-AUC, Recall@budget, Brier, ECE, hard-negative FPR) recorded in the manifest and tracked in MLflow.
3. **Calibrator Paired & Verified (`kind in PAYER_APP, PAYEE_MULE`):** `CalibrationMetadata` and matching `model_version` checksum-verified calibrator file must exist.
4. **Model Card Present (`model_card_path`):** Intended use, out-of-scope uses, fairness/slice limitations, and synthetic data caveats documented.
5. **Named Human Approver (`approved_by`):** Non-empty reviewer identity logged in `registry_audit_log.jsonl`.
6. **Artifact Integrity (`SHA-256`):** model JSON, ONNX binary and calibrator files (no pickle anywhere) are read once, hashed and loaded from the same bytes (`sha256_bytes`, no check-then-load race); the ONNX sha256 is mandatory in the manifest.

## 3. Deployment & Atomic Rollback

- Promoting a version to `DEPLOYED` automatically transitions the prior active `DEPLOYED` version of the same `kind` to `RETIRED` while preserving its manifest and artifacts on disk.
- Calling `LocalModelRegistry.rollback(kind=..., target_version=..., actor=..., reason=...)` validates that `target_version` was previously approved, retires the failing active version, re-activates the target version with `rollback_from_version`, and appends an audit entry (`model.rollback`).

## 4. Non-Auto-Retraining Rule

Drift & health monitoring (`ai/monitoring/reports.py`) can flag `WATCH`, `DEGRADED`, or `CRITICAL` status and output `RetrainingRecommendation(recommended=True, requires_human_approval=True, auto_retrain_triggered=False)`. **PRAHARI explicitly prohibits silent autonomous model retraining or silent weight swapping in production.**
