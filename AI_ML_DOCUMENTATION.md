# PRAHARI AI/ML Documentation

- **Canonical Evaluation Report**: [ML_EVALUATION_REPORT.md](ML_EVALUATION_REPORT.md)
- **End-to-End Pipeline & Data Contracts**: [DATA_FLOW_INVENTORY.md](DATA_FLOW_INVENTORY.md)

## Implemented Components in `ai/`

1. **Tabular Risk Models**: LightGBM (`payer-lgbm-v1`), XGBoost, and MLP baselines exported to **ONNX** with **JSON-only** isotonic/Platt calibrators (all `pickle` files removed in Part 4) and SHA-256 manifest verification (`ai/artifacts/manifests/*.manifest.json`).
2. **Graph Intelligence**: PyTorch Geometric GraphSAGE/GAT hybrid models (`mule-hybrid-v1`) trained on synthetic transaction graphs for mule cluster scoring.
3. **Backend Bridge (`backend/src/prahari/adapters/models/ai_bridge.py`)**: `AiPayerModelBridge` loads `LocalPayerRiskProvider` + `Part1PayerModelAdapter` when `PAYER_MODEL_PROVIDER=onnx` and fails closed cleanly to YAML `BaselinePayerModel` on missing/corrupt artifacts.
4. **Grounded Investigator (`ai/investigator/` + `backend/src/prahari/application/investigator/generator.py`)**: Synthesizes evidence-cited investigative drafts from live case bundles + synthetic policy RAG (`rag/retrieval.py`) wrapped with prompt-injection delimiters (`safety.py`), requiring human approval (`DraftStatus.PENDING_REVIEW` -> `APPROVED`).
