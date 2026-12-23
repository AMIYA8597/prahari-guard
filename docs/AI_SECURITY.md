# PRAHARI — AI, ML & Graph Security Architecture

## 1. Strict Advisory Boundaries

- **AI Investigator (`ai/investigator/`):** Strictly advisory and read-only. Outputs require human review (`requires_human_review=True`) and cannot freeze accounts, approve holds, submit STRs/NCRPs, or alter policies.
- **Predictive Models (`ai/models/`, `ai/inference/`):** Model outputs are calibrated risk probabilities consumed alongside deterministic policy YAML thresholds under tenant governance. Unapproved models cannot serve in gated production flows (`require_approved=True`).

## 2. Prompt Injection & Output Grounding Controls

1. **Tool Boundary Enforcement (`InvestigatorToolRegistry`):** Any non-read-only tool invocation (`execute_freeze`, `approve_hold`, `file_str`, `update_policy`, etc.) raises `ToolPermissionError`. All tool reads verify `tenant_id` (`TenantNotFoundError` across tenants).
2. **Unicode Normalization & Untrusted Data Delimiting (`ai/investigator/safety.py`):**
   - `normalize_untrusted_text()` applies NFKC Unicode normalization and strips invisible zero-width evasion characters (`\u200b-\u200f`, `\u202a-\u202e`, `\u2060`, `\ufeff`).
   - Case notes, transaction memos, retrieved policy chunks, and `question` (`wrap_untrusted_text("operator_question", ...)`) are delimited inside `<UNTRUSTED_DATA ...>` boundaries after escaping closing tag lookalikes.
   - `scan_for_injection()` and `scan_for_unauthorized_action_request()` flag coercion patterns (`ignore_instructions`, `override_policy`, `system_prompt_exfil`, `tag_spoofing`, `role_override`, `execute_freeze`, `release_hold`, `file_str`, `change_policy`).
3. **Scoped RAG & Injection Quarantine (`ai/rag/retrieval.py`):** Pre-filters chunks by tenant scope, source classification (`DRAFT_REGULATION` carries mandatory non-binding warnings), and `detect_suspicious_instruction()` before ranking.
4. **Fail-Closed Grounding Validator (`ai/investigator/graph.py`, `validation.py`):**
   - Checks every `EV:` identifier against verified case evidence, validates INR monetary figures against structured facts, ensures every `OBSERVED_FACT` claim cites `evidence_ids`, enforces language/draft warnings, and ensures `requires_human_review=True`.
   - When `val_errors` is non-empty, `GroundedInvestigatorAgent.run()` suppresses unvalidated/hallucinated prose (`narrative_markdown`, `executive_summary`, `claims=[]`), emits a deterministic fail-closed block message, and sets `validation_passed=False` (`SEC-010`).

## 3. Safe Model & Calibrator Serialization (`CWE-502` Remediation)

- **Zero Pickle Inference & Training (`SEC-004`):** Removed `pickle` / `pickle.load` from `ai/calibration/calibrator.py`, `ai/models/payer/model.py`, and `ai/models/mule/model.py`, and migrated committed artifacts in `ai/artifacts/` to safe formats:
  - Payer LightGBM: `payer-lgbm-v1.onnx` + JSON booster envelope (`payer-lgbm-v1.lgbm.json`).
  - Mule XGBoost & Hybrid: native XGBoost JSON (`mule-xgb-tabular-v1.xgb.json`, `mule-hybrid-v1.xgb.json`).
  - Calibrators: pure JSON parameters (`*_calibrator.json`).
- **Mandatory Integrity Verification:** `ProbabilityCalibrator.load`, `PayerLightGBMModel.load`, `MuleXGBoostModel.load`, and ONNX loaders require a non-null SHA-256 checksum matching `ModelManifest` and raise `ValueError` on mismatch or missing digest. Each artifact is read once and both hashed and deserialized from the same bytes (`sha256_bytes`), so the file cannot change between the check and the load; the ONNX session is built from the verified bytes (`InferenceSession(onnx_bytes, ...)`). Tests: `tests/inference/test_artifact_integrity.py`.
- **Verification:** `uv run bandit -r . -x ./.venv,./tests -q` in `ai/` reports **0 issues**; `tests/security/test_investigator_security.py` verifies zero-width evasion detection, fail-closed hallucination blocking, and checksum enforcement.

## 4. Graph & Trace DoS Protection

`backend/src/prahari/domain/trace.py` (`TraceParams`) enforces strict computational caps across `run_trace()`: `window=72h`, `max_hops=6`, `max_nodes=500`, `max_debits_per_node=200`, `min_follow_paise=10_000`. Dense cyclic graphs terminate cleanly with `truncated=True` (`PT-GRAPH-01`).
