# Drift & Model Health Report: `payer_app_risk` (`payer-lgbm-v1`)

- **Generated at (UTC):** 2026-12-13T14:24:34.750359+00:00
- **Overall status:** `WATCH`
- **Retraining recommended:** `False` (auto_retrain_triggered=`False`, requires_human_approval=`True`)

## 1. Feature Drift
- Reference rows: 5457 | Current rows: 5704
- Max PSI: 0.0894 | Drifted features: ['amount_paise', 'payee_account_age_days']

| Feature | PSI | KS Stat | KS p-value | Missing Delta | Severity |
| --- | ---: | ---: | ---: | ---: | --- |
| `amount_paise` | 0.0126 | 0.0311 | 0.008895 | +0.0000 | WATCH |
| `amount_z_score` | 0.0057 | 0.0203 | 0.2018 | -0.0049 | NORMAL |
| `out_count_1h` | 0.0027 | 0.0054 | 1 | +0.0000 | NORMAL |
| `out_count_24h` | 0.0064 | 0.0195 | 0.2348 | +0.0000 | NORMAL |
| `first_time_payee` | 0.0000 | 0.0028 | 1 | +0.0000 | NORMAL |
| `payee_account_age_days` | 0.0894 | 0.0573 | 0 | +0.0000 | WATCH |

## 2. Prediction & Outcome Health
- Score PSI: 0.0067 (alert rate ref=0.0158 vs cur=0.0091)
- Calibration status: `NORMAL` — Evaluated across 5704 matured labeled outcomes.
- Concept drift status: `WATCH` — Concept drift check completed on 5704 matured outcomes (104 fraud).
- Latency p50/p95/p99: 0.07 / 0.09 / 0.10 ms (fallback_rate=0.0000, status=NORMAL)
