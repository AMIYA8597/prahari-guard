# PRAHARI Explainability Design & Validation

## 1. Real-Time Payer SHAP Explanations

- Implemented in [payer_shap.py](file:///d:/work/prahari-Guard/ai/explainability/payer_shap.py) and [reason_mapper.py](file:///d:/work/prahari-Guard/ai/explainability/reason_mapper.py).
- Every real-time `PayerRiskAssessment` attaches at most `3` top contributing factors (`ReasonContributionItem`), sorted by absolute log-odds contribution weighted for risk-increasing signals.
- **Audience Separation:**
  - `analyst_text`: Technical operational summary (e.g., `"The payment amount is elevated compared with the payer's prior executed baseline."`).
  - `customer_text`: Clear plain-language safety prompt (e.g., `"This payment is larger than your usual transfers. Pause and double-check."`). Never exposes internal model thresholds or anti-evasion parameters.

## 2. Mule & Graph Evidence Explanations

- Implemented in [mule_explanations.py](file:///d:/work/prahari-Guard/ai/explainability/mule_explanations.py) and [graph_explanations.py](file:///d:/work/prahari-Guard/ai/explainability/graph_explanations.py).
- Combines top tabular XGBoost feature importances/SHAP drivers with concrete point-in-time graph sub-evidence (`FAN_IN_BURST`, `CROSS_INSTITUTION_FLOW`, `SHARED_DEVICE_RELATIONSHIP`, `SHARED_MOBILE_RELATIONSHIP`).
- Every `GraphEvidenceItem` carries real `supporting_account_refs` / `supporting_txn_refs`, explicit `time_window`, `model_version`, `graph_snapshot_version`, and mandatory `confidence_limitation` wording (e.g., clarifying that a shared device or IP does not prove common ownership).

## 3. Anti-Hallucination & Non-Causal Validation

Enforced by [explanation_validator.py](file:///d:/work/prahari-Guard/ai/explainability/explanation_validator.py):
- Finite attribution values only (`NaN`/`Inf` rejected).
- Reason count bounded (`<= 3` for payer outputs).
- Forbidden causal overclaim phrases (`"caused a scam"`, `"proves fraud"`, `"proves the same person"`, `"conclusive proof of fraud"`) rejected.
- All graph `supporting_account_refs` and `supporting_txn_refs` verified against real snapshot entities.
