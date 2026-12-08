# Drift & Model Health Report: `payer_app_risk` (`payer-lgbm-v1`)

- **Generated at (UTC):** 2026-12-05T18:09:30.282235+00:00
- **Overall status:** `CRITICAL`
- **Retraining recommended:** `True` (auto_retrain_triggered=`False`, requires_human_approval=`True`)

## 1. Feature Drift
- Reference rows: 5485 | Current rows: 5898
- Max PSI: 0.0805 | Drifted features: ['out_count_24h', 'payee_account_age_days']

| Feature | PSI | KS Stat | KS p-value | Missing Delta | Severity |
| --- | ---: | ---: | ---: | ---: | --- |
| `amount_paise` | 0.0088 | 0.0298 | 0.01262 | +0.0000 | NORMAL |
| `amount_z_score` | 0.0072 | 0.0188 | 0.2781 | -0.0136 | NORMAL |
| `out_count_1h` | 0.0018 | 0.0135 | 0.6753 | +0.0000 | NORMAL |
| `out_count_24h` | 0.0062 | 0.0316 | 0.006581 | +0.0000 | WATCH |
| `first_time_payee` | 0.0000 | 0.0093 | 0.9628 | +0.0000 | NORMAL |
| `payee_account_age_days` | 0.0805 | 0.0608 | 0 | +0.0000 | WATCH |

## 2. Prediction & Outcome Health
- Score PSI: 0.0013 (alert rate ref=0.0228 vs cur=0.0156)
- Calibration status: `NORMAL` — Evaluated across 5898 matured labeled outcomes.
- Concept drift status: `CRITICAL` — Concept drift check completed on 5898 matured outcomes (117 fraud).
- Latency p50/p95/p99: 1.90 / 2.88 / 2.98 ms (fallback_rate=0.0000, status=NORMAL)
