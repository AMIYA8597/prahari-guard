# PRAHARI Data, Prediction, Calibration & Concept Drift Monitoring

Config source: [drift.yaml](file:///d:/work/prahari-Guard/ai/config/drift.yaml). Implementation: `ai/monitoring/`.

## 1. Monitored Dimensions

| Dimension | Module | Statistical Method | Default Thresholds |
| --- | --- | --- | --- |
| **Feature / Covariate Drift** | [data_drift.py](file:///d:/work/prahari-Guard/ai/monitoring/data_drift.py) | Reference-quantile PSI, 2-sample KS test (`ks_alpha=0.01`), missingness delta, plus Evidently `DataDriftPreset` HTML/JSON export | `watch >= 0.10`, `degraded >= 0.20`, `critical >= 0.30` |
| **Prediction Score Drift** | [prediction_monitor.py](file:///d:/work/prahari-Guard/ai/monitoring/prediction_monitor.py) | Score PSI, mean delta, LOW/MEDIUM/HIGH band shift | `score_psi >= 0.10 / 0.20 / 0.30` |
| **Calibration Health** | [calibration_monitor.py](file:///d:/work/prahari-Guard/ai/monitoring/calibration_monitor.py) | Brier score, ECE, empirical vs mean predicted probability gap | `ece >= 0.05 / 0.08 / 0.12` |
| **Concept Drift** | [concept_drift.py](file:///d:/work/prahari-Guard/ai/monitoring/concept_drift.py) | Matured-outcome PR-AUC & Recall@5% drop vs validation baseline | `pr_auc_drop >= 0.03 / 0.07 / 0.12` |
| **Runtime Inference SLA** | [performance_monitor.py](file:///d:/work/prahari-Guard/ai/monitoring/performance_monitor.py) | Latency `p50`/`p95`/`p99`, `fallback_rate` vs 100 ms SLA | Critical if `p95 > 100 ms` or `fallback_rate >= 0.25` |

## 2. Delayed Outcome Handling (`LABELS_UNAVAILABLE`)

Financial crime labels arrive asynchronously after victim complaints or mule investigations mature (7–45+ days). `evaluate_calibration_health` and `evaluate_concept_drift` require at least `min_labeled_rows=30` with both classes represented; otherwise they return `status="LABELS_UNAVAILABLE"` cleanly without failing or fabricating outcome metrics.

## 3. Governed Reporting & No Auto-Retrain

[reports.py](file:///d:/work/prahari-Guard/ai/monitoring/reports.py) aggregates all signals into JSON + Markdown reports (`payer_drift_amount_smurfing.json`, `.md`, and `evidently_amount_smurfing.html`). Even under `CRITICAL` drift, `RetrainingRecommendation` enforces:
- `auto_retrain_triggered = False`
- `requires_human_approval = True`
