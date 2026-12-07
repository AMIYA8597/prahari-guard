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
