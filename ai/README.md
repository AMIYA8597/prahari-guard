# PRAHARI AI (`ai/`)

Layer 2 Intelligence Platform for PRAHARI:
- **Path A (Real-Time Payer APP Scam Risk):** LightGBM + Probability Calibration + SHAP + ONNX CPU Inference
- **Path B (Periodic Mule-Network Risk):** Heterogeneous Graph (`Account`, `Device`, `Mobile`, `Institution`) + GraphSAGE / GAT + Hybrid XGBoost
- **Path C (AI Investigator):** Read-only Tooling + Scoped Regulatory RAG + LangGraph Workflow + Evidence-ID Validation + Multilingual Drafts (`en`, `hi`, `bn`)
- **Simulation & Governance:** ScamWorld Synthetic Ecosystem, AMLworld/PaySim Ingestion, MLflow Tracking, Drift Monitoring

## Local CPU Setup

```powershell
cd ai
uv sync
uv run pytest
```

## Artifacts and portability

- Manifests and reports store artifact paths **relative to `ai/`** (for example `artifacts/models/payer-lgbm-v1.onnx`) via `reproducibility.portable_artifact_ref`; the loader also resolves legacy Windows paths on Linux. Every artifact is sha256-verified against its manifest before use.
- Model binaries are not tracked in git; a fresh clone has manifests but no binaries, and the backend then falls back to the YAML baseline (or, in prod, refuses to start; see below).

## Train/serve parity

`build_offline_payer_feature_dataset(..., serving_parity=True)` (used by `models/payer/train.py`) snapshots each point-in-time history into the backend's fs-1 vector and builds features with the serving function `compute_online_payer_features_from_fs1`, so training sees exactly what live scoring computes. `tests/unit/test_features.py` asserts equality for every model column. Signals the live path cannot supply yet (previous-txn gap, 30-day percentile, declared-profile ratio, incoming flows, time-of-day history, trusted-contact state) are therefore neutral in training too. The tracked `payer-lgbm-v1` was trained before this mode existed and should be retrained as a new version.

## Model registry gates (`inference/registry.py`)

- Forward-only states; `DEPLOYED` only from `APPROVED`; `RETIRED` is terminal for `promote` (use `rollback`).
- Separation of duties: the identity recorded as `trained_by` (set via `register(..., registered_by=...)` or `scripts/register_model.py --set-trainer VERSION --approver NAME`) cannot approve or deploy that model; a model with no recorded trainer cannot be approved.
- `approved_by`/`approved_at` are written only by the approval step; deploy and rollback keep them.
- Rollback requires a reason and a version that was approved before, and re-runs the leakage/metrics/calibration/model-card gates.
- Manifest writes are atomic (temp file + rename) and every action is appended to `registry_audit_log.jsonl`.

## Running in the backend container

The default `backend/Dockerfile` does not include `ai/`. Build the opt-in image from the repo root to run the ONNX bridge and the LangGraph investigator:

```powershell
docker build -f docker/backend-ai.Dockerfile -t prahari-backend:ai .
```

It installs the hash-pinned runtime deps from `ai/uv.lock` (no torch/training extras) and puts `ai/` on `PYTHONPATH`. Mount model binaries at `/app/ai/artifacts/models` and calibrators at `/app/ai/artifacts/calibrators`. With `ENV=prod` and `PAYER_MODEL_PROVIDER=onnx` the API refuses to start unless the manifest is `APPROVED` and the checksums match. CI builds this image and smoke-tests the imports, the RAG corpus and the strict refusal.
