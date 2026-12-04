# Prahari Feature Schema (`fs-1`)

> Single canonical inventory of online scoring features (`FeatureSchemaFs1`) shared by the
> InMemory, Redis (`features_v1.lua`), and Postgres feature stores and stored verbatim in
> `payment_decisions.feature_snapshot`. Verified automatically against Python definitions
> by `tests/unit/test_features_streaming.py`.

## Schema version: `fs-1`

| Field | Type | Source / Computation | Notes |
| --- | --- | --- | --- |
| `out_count_1h` | `int \| null` | Payer attempts in `[now - 1h, now]` | Redis zset `vel:{t}:{p}` |
| `out_sum_1h_paise` | `int \| null` | Integer paise sum of 1h attempts | Exact sum |
| `out_count_24h` | `int \| null` | Payer attempts in `[now - 24h, now]` | Redis zset `vel:{t}:{p}` |
| `out_sum_24h_paise` | `int \| null` | Integer paise sum of 24h attempts | Exact sum |
| `out_count_7d` | `int \| null` | Payer attempts across last 168 UTC hour buckets | Redis hash `vel7:{t}:{p}` |
| `out_sum_7d_paise` | `int \| null` | Integer paise sum across last 168 UTC hour buckets | Exact sum |
| `new_payees_7d` | `int \| null` | First-time payees initiated across last 168 UTC hour buckets | Tracked per bucket `np:<hour>` |
| `payer_amount_stats_n` | `int \| null` | Count of `EXECUTED` debits in Welford state | Never updated on attempts |
| `payer_amount_mean_log` | `float \| null` | Welford mean of `log1p(amount_paise / 100.0)` | S9.3 |
| `payer_amount_m2_log` | `float \| null` | Welford `M2` sum of squared deviations | S9.3 |
| `payer_median_daily_outflow_30d_paise` | `int \| null` | Payer median daily executed outflow over 30d | Integer paise |
| `liquidity_event_72h` | `bool \| null` | Any FD/RD break or loan top-up within 72h | `liquidity_events` |
| `first_time_payee` | `bool \| null` | No prior `EXECUTED` payment in `payee_edges` | `payment_count == 0` |
| `payee_payment_count` | `int \| null` | Prior `EXECUTED` count to `payee_bidx` | `payee_edges.payment_count` |
| `payee_total_paise` | `int \| null` | Prior `EXECUTED` paise sum to `payee_bidx` | `payee_edges.total_paise` |
| `payee_whitelisted_effective` | `bool \| null` | `whitelist_effective_at <= now` | Cooling period enforced |
| `payee_local_mule_score` | `float \| null` | Latest `mule_scores.score` for beneficiary if local | Null for external payee |
| `payee_consortium_level` | `str \| null` | `consortium_identifiers.risk_level` for `payee_net_id` | Cross-bank cache / RPC |
| `payee_mobile_risk_level` | `str \| null` | `mobile_risk.level` when active | S9.8 prior |
| `payee_revoked_mobile` | `bool \| null` | True when `payee_net_id` exists in `revoked_mobiles` | Triggers `HOLD_FOR_REVIEW` |
| `payee_account_age_days` | `int \| null` | Local beneficiary `floor((now - opened_at) / 1d)` | Null if unknown/external |
| `payee_account_type_class` | `str \| null` | Local beneficiary `account_type` or `"UNKNOWN"` | Used in `R005_APP_LAG` |
| `payee_verified_merchant` | `bool \| null` | Local merchant verification / corporate class | False/null if unknown |
