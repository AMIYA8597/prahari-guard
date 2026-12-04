# PRAHARI — Layer 2: AI / ML

> Reserved for Layer 2 (AI/ML). No production ML training or inference code is included in Layer 1.

## Planned Scope

- **ScamWorld Simulator:** Synthetic multi-bank APP scam and mule-ring generator producing Parquet datasets outside the free Postgres database.
- **Trained Models:** LightGBM / GNN models exported to ONNX (`< 10 ms` p95 CPU inference) implementing `prahari.domain.scoring.PayerRiskModel` and `MuleRiskModel` against `prahari.domain.features` (`FEATURE_SCHEMA_VERSION = "fs-1"`).
- **LLM Investigator:** Machine client (`investigator:read_evidence`, `investigator:write_draft`) reading `/v1/investigator/cases/{id}/evidence-bundle` and submitting citation-validated drafts for human approval.

See `docs/layer-contracts.md` (Section S16) for the exact integration contracts exposed by Layer 1.
