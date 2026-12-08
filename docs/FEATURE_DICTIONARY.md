# PRAHARI — Feature Dictionary

> Auto-generated from `ai/features/registry.py` (`FEATURE_REGISTRY`). Total registered features: **91**.

| Name | Version | Type | Window | Source | Formula | Missing Behaviour | Leakage Guard | Models |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `amount_paise` | `fs-2` | `int` | `point_in_time` | `payment_request` | `amount_paise` | required > 0 | none | payer_app_lightgbm |
| `log1p_amount_inr` | `fs-2` | `float` | `point_in_time` | `payment_request` | `log1p(amount_paise / 100.0)` | 0.0 if <=0 | none | payer_app_lightgbm |
| `amount_z_score` | `fs-2` | `float|null` | `all_prior_executed` | `welford_executed_stats` | `(log1p(amt_inr) - mean) / std if n >= 5` | NaN + amount_z_missing=1 | must exclude current & future attempts | payer_app_lightgbm |
| `amount_percentile_30d` | `fs-2` | `float|null` | `30d` | `transactions` | `rank(amount_paise) / n_prior_30d` | 0.5 if no history | strictly event_ts < t | payer_app_lightgbm |
| `amount_to_hist_median_ratio` | `fs-2` | `float|null` | `30d` | `transactions` | `amount_paise / max(median_prior, 100)` | 1.0 if no history | strictly event_ts < t | payer_app_lightgbm |
| `amount_to_30d_daily_median_ratio` | `fs-2` | `float|null` | `30d` | `fs-1.payer_median_daily_outflow_30d_paise` | `amount_paise / max(daily_med, 100)` | 1.0 if null | strictly event_ts < t | payer_app_lightgbm |
| `amount_to_declared_profile_ratio` | `fs-2` | `float|null` | `static_profile` | `accounts.declared_profile` | `amount_paise / max(declared_monthly, 100)` | 0.0 if undeclared | profile at account opening | payer_app_lightgbm |
| `time_since_prev_txn_seconds` | `fs-2` | `float|null` | `last_txn` | `transactions` | `(t - t_prev).total_seconds()` | NaN if first txn | strictly t_prev < t | payer_app_lightgbm |
| `hour_ist` | `fs-2` | `int` | `point_in_time` | `payment_request` | `event_ts.astimezone(IST).hour` | never null | none | payer_app_lightgbm |
| `is_night_ist` | `fs-2` | `bool` | `point_in_time` | `payment_request` | `hour_ist >= 23 or hour_ist < 5` | false | none | payer_app_lightgbm |
| `is_weekend_ist` | `fs-2` | `bool` | `point_in_time` | `payment_request` | `weekday_ist >= 5` | false | none | payer_app_lightgbm |
| `out_count_1h` | `fs-2` | `int` | `1h` | `fs-1.out_count_1h` | `count(debits in [t-1h, t))` | 0 | exclude future attempts | payer_app_lightgbm |
| `out_sum_1h_paise` | `fs-2` | `int` | `1h` | `fs-1.out_sum_1h_paise` | `sum(amount_paise in [t-1h, t))` | 0 | exclude future attempts | payer_app_lightgbm |
| `out_count_24h` | `fs-2` | `int` | `24h` | `fs-1.out_count_24h` | `count(debits in [t-24h, t))` | 0 | exclude future attempts | payer_app_lightgbm |
| `out_sum_24h_paise` | `fs-2` | `int` | `24h` | `fs-1.out_sum_24h_paise` | `sum(amount_paise in [t-24h, t))` | 0 | exclude future attempts | payer_app_lightgbm |
| `out_count_7d` | `fs-2` | `int` | `7d` | `fs-1.out_count_7d` | `count(debits in 168h)` | 0 | exclude future attempts | payer_app_lightgbm |
| `out_sum_7d_paise` | `fs-2` | `int` | `7d` | `fs-1.out_sum_7d_paise` | `sum(amount_paise in 168h)` | 0 | exclude future attempts | payer_app_lightgbm |
| `in_count_24h` | `fs-2` | `int` | `24h` | `transactions` | `count(credits in [t-24h, t))` | 0 | exclude future credits | payer_app_lightgbm |
| `in_sum_24h_paise` | `fs-2` | `int` | `24h` | `transactions` | `sum(credit_paise in [t-24h, t))` | 0 | exclude future credits | payer_app_lightgbm |
| `new_payees_7d` | `fs-2` | `int` | `7d` | `fs-1.new_payees_7d` | `count_distinct(new payees in 168h)` | 0 | exclude future payees | payer_app_lightgbm |
| `failed_count_24h` | `fs-2` | `int` | `24h` | `transactions` | `count(failed in [t-24h, t))` | 0 | strictly t_prev < t | payer_app_lightgbm |
| `payment_acceleration_1h_vs_24h` | `fs-2` | `float` | `1h vs 24h` | `velocity` | `out_count_1h / max(out_count_24h / 24.0, 0.1)` | 0.0 | strictly prior | payer_app_lightgbm |
| `freq_deviation_ratio` | `fs-2` | `float|null` | `24h vs 7d` | `velocity` | `out_count_24h / max(out_count_7d / 7.0, 0.2)` | 0.0 | strictly prior | payer_app_lightgbm |
| `time_of_day_deviation` | `fs-2` | `float|null` | `30d` | `transactions` | `min(|h - mean_h|, 24 - |h - mean_h|)` | 0.0 if <3 txns | strictly prior | payer_app_lightgbm |
| `new_payee_rate_7d` | `fs-2` | `float` | `7d` | `velocity` | `new_payees_7d / max(out_count_7d, 1)` | 0.0 | strictly prior | payer_app_lightgbm |
| `first_time_payee` | `fs-2` | `bool` | `all_prior` | `fs-1.first_time_payee` | `payee_payment_count == 0` | true | strictly prior edges | payer_app_lightgbm |
| `payee_payment_count` | `fs-2` | `int` | `all_prior` | `fs-1.payee_payment_count` | `count(prior executed to payee)` | 0 | strictly prior edges | payer_app_lightgbm |
| `payee_total_paise` | `fs-2` | `int` | `all_prior` | `fs-1.payee_total_paise` | `sum(prior executed paise to payee)` | 0 | strictly prior edges | payer_app_lightgbm |
| `payee_whitelisted_effective` | `fs-2` | `bool` | `point_in_time` | `fs-1.payee_whitelisted_effective` | `whitelist_effective_at <= t` | false | cooling period enforced | payer_app_lightgbm |
| `payee_account_age_days` | `fs-2` | `int|null` | `point_in_time` | `fs-1.payee_account_age_days` | `floor((t - payee.opened_at)/1d)` | NaN + payee_age_missing=1 | opened_at <= t | payer_app_lightgbm |
| `payee_verified_merchant` | `fs-2` | `bool` | `point_in_time` | `fs-1.payee_verified_merchant` | `verified_merchant` | false | none | payer_app_lightgbm |
| `time_since_payee_added_hours` | `fs-2` | `float|null` | `all_prior` | `payee_edges` | `(t - first_seen_at).hours` | 0.0 if first_time | strictly prior | payer_app_lightgbm |
| `payee_hist_frequency_30d` | `fs-2` | `float` | `30d` | `payee_edges` | `payee_payment_count / 30.0` | 0.0 | strictly prior | payer_app_lightgbm |
| `payee_local_mule_score` | `fs-2` | `float|null` | `periodic_snapshot` | `fs-1.payee_local_mule_score` | `latest mule_scores.score before t` | NaN + payee_risk_missing=1 | must predate t | payer_app_lightgbm |
| `beneficiary_risk_freshness_hours` | `fs-2` | `float|null` | `point_in_time` | `mule_scores.computed_at` | `(t - computed_at).hours` | NaN if unavailable | computed_at <= t | payer_app_lightgbm |
| `liquidity_event_72h` | `fs-2` | `bool` | `72h` | `fs-1.liquidity_event_72h` | `any(liquidity_events in [t-72h, t])` | false | event occurred <= t | payer_app_lightgbm |
| `session_on_active_call` | `fs-2` | `bool` | `point_in_time` | `session_signals` | `session.on_active_call` | false | explicit telemetry input only | payer_app_lightgbm |
| `session_call_duration_seconds` | `fs-2` | `int` | `point_in_time` | `session_signals` | `session.call_duration_seconds` | 0 | explicit telemetry input only | payer_app_lightgbm |
| `session_screen_share_active` | `fs-2` | `bool` | `point_in_time` | `session_signals` | `session.screen_share_active` | false | explicit telemetry input only | payer_app_lightgbm |
| `session_remote_access_app` | `fs-2` | `bool` | `point_in_time` | `session_signals` | `session.remote_access_app_present` | false | explicit telemetry input only | payer_app_lightgbm |
| `session_new_device` | `fs-2` | `bool` | `point_in_time` | `session_signals` | `session.new_device` | false | none | payer_app_lightgbm |
| `trusted_contact_active` | `fs-2` | `bool` | `point_in_time` | `customers.trusted_contacts` | `effective_from <= t and not revoked` | false | respect 24h cooling | payer_app_lightgbm |
| `unusual_contact_context` | `fs-2` | `bool` | `point_in_time` | `session_signals` | `unusual_contact_context` | false | none | payer_app_lightgbm |
| `payer_amount_stats_n` | `fs-2` | `int` | `all_prior` | `fs-1.payer_amount_stats_n` | `n_executed_prior` | 0 | never includes current attempt | payer_app_lightgbm |
| `amount_z_missing` | `fs-2` | `bool` | `point_in_time` | `derived` | `amount_z_score is None` | false | none | payer_app_lightgbm |
| `payee_age_missing` | `fs-2` | `bool` | `point_in_time` | `derived` | `payee_account_age_days is None` | false | none | payer_app_lightgbm |
| `payee_risk_missing` | `fs-2` | `bool` | `point_in_time` | `derived` | `payee_local_mule_score is None` | false | none | payer_app_lightgbm |
| `account_age_days` | `mule-features-v2` | `int` | `point_in_time` | `fs-1.mule_features` | `floor((cutoff - opened_at)/1d)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb, graph_node |
| `account_activity_age_days` | `mule-features-v2` | `float` | `all_prior` | `transactions` | `(cutoff - min_txn_ts).days` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `dormancy_period_days` | `mule-features-v2` | `float` | `90d` | `transactions` | `max_gap_days_prior` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `declared_monthly_credit_paise` | `mule-features-v2` | `int` | `static_profile` | `accounts` | `declared_monthly_credit_paise` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `declared_ratio_30d` | `mule-features-v2` | `float|null` | `30d` | `fs-1.mule_features` | `credits_30d_paise / declared_monthly_credit_paise` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb, graph_node |
| `txn_count_30d` | `mule-features-v2` | `int` | `30d` | `transactions` | `count(txns in [cutoff-30d, cutoff])` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `credits_24h_count` | `mule-features-v2` | `int` | `24h` | `fs-1.mule_features` | `count(credits in 24h)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb, graph_node |
| `credits_24h_paise` | `mule-features-v2` | `int` | `24h` | `fs-1.mule_features` | `sum(credit_paise in 24h)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb, graph_node |
| `debits_24h_count` | `mule-features-v2` | `int` | `24h` | `transactions` | `count(debits in 24h)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `debits_24h_paise` | `mule-features-v2` | `int` | `24h` | `transactions` | `sum(debit_paise in 24h)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `incoming_amount_30d_paise` | `mule-features-v2` | `int` | `30d` | `fs-1.mule_features` | `sum(credit_paise in 30d)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `outgoing_amount_30d_paise` | `mule-features-v2` | `int` | `30d` | `transactions` | `sum(debit_paise in 30d)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `unique_senders_30d` | `mule-features-v2` | `int` | `30d` | `transactions` | `nunique(payer_account_ref in 30d)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `unique_receivers_30d` | `mule-features-v2` | `int` | `30d` | `transactions` | `nunique(payee_account_ref in 30d)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `distinct_payers_24h` | `mule-features-v2` | `int` | `24h` | `fs-1.mule_features` | `nunique(payer_24h)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb, graph_node |
| `distinct_payer_banks_24h` | `mule-features-v2` | `int` | `24h` | `fs-1.mule_features` | `nunique(payer_institution_24h)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `distinct_payees_24h` | `mule-features-v2` | `int` | `24h` | `transactions` | `nunique(payee_24h)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `incoming_hhi_concentration` | `mule-features-v2` | `float` | `30d` | `transactions` | `sum((share_i)^2)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `outgoing_hhi_concentration` | `mule-features-v2` | `float` | `30d` | `transactions` | `sum((share_j)^2)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `counterparty_institution_diversity` | `mule-features-v2` | `int` | `30d` | `transactions` | `nunique(counterparty_inst)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `incoming_to_outgoing_ratio_30d` | `mule-features-v2` | `float` | `30d` | `transactions` | `out_30d / max(in_30d, 1)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `pass_through_ratio_1h` | `mule-features-v2` | `float|null` | `72h_lots` | `fs-1.streaming.update_dwell` | `fast_out_1h / matched_total` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb, graph_node |
| `median_dwell_minutes` | `mule-features-v2` | `float|null` | `72h_lots` | `fs-1.streaming.weighted_median` | `weighted_median(dwell_minutes, paise)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb, graph_node |
| `estimated_retained_fraction` | `mule-features-v2` | `float` | `30d` | `transactions` | `clip((in - out)/in, -1, 1)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `same_day_outgoing_fraction` | `mule-features-v2` | `float` | `72h_lots` | `fifo_dwell` | `out_24h_matched / max(matched_total, 1)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `amount_fragmentation_ratio` | `mule-features-v2` | `float` | `30d` | `transactions` | `std_out / max(mean_out, 1)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `inter_arrival_cv` | `mule-features-v2` | `float` | `30d` | `transactions` | `std(dt) / max(mean(dt), 1)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `burstiness_index` | `mule-features-v2` | `float` | `30d` | `transactions` | `(std(dt)-mean(dt))/(std(dt)+mean(dt))` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb |
| `dormant_reactivated` | `mule-features-v2` | `bool` | `90d` | `fs-1.mule_features` | `max_prior_gap_days >= 30 and recent_24h >= 3` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb, graph_node |
| `new_device_before_burst` | `mule-features-v2` | `bool` | `7d` | `fs-1.mule_features` | `any(session_new_device in burst)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb, graph_node |
| `shared_device_count` | `mule-features-v2` | `int` | `all_prior` | `relationships` | `count_distinct(co_device_accounts)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb, graph_stats |
| `shared_mobile_count` | `mule-features-v2` | `int` | `all_prior` | `relationships` | `count_distinct(co_mobile_accounts)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb, graph_stats |
| `account_relationship_count` | `mule-features-v2` | `int` | `all_prior` | `relationships` | `count(rel_edges)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_xgb, graph_stats |
| `graph_in_degree` | `mule-features-v2` | `int` | `all_prior` | `graph` | `in_degree(account)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_hybrid, graph_stats |
| `graph_out_degree` | `mule-features-v2` | `int` | `all_prior` | `graph` | `out_degree(account)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_hybrid, graph_stats |
| `graph_weighted_in_log` | `mule-features-v2` | `float` | `all_prior` | `graph` | `log1p(sum_in_inr)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_hybrid, graph_stats |
| `graph_weighted_out_log` | `mule-features-v2` | `float` | `all_prior` | `graph` | `log1p(sum_out_inr)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_hybrid, graph_stats |
| `graph_unique_senders` | `mule-features-v2` | `int` | `all_prior` | `graph` | `nunique(in_neighbors)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_hybrid, graph_stats |
| `graph_unique_receivers` | `mule-features-v2` | `int` | `all_prior` | `graph` | `nunique(out_neighbors)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_hybrid, graph_stats |
| `graph_institution_diversity` | `mule-features-v2` | `int` | `all_prior` | `graph` | `nunique(neighbor_inst)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_hybrid, graph_stats |
| `graph_shared_device_degree` | `mule-features-v2` | `int` | `all_prior` | `graph` | `count_2hop_device_accounts` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_hybrid, graph_stats |
| `graph_shared_mobile_degree` | `mule-features-v2` | `int` | `all_prior` | `graph` | `count_2hop_mobile_accounts` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_hybrid, graph_stats |
| `graph_two_hop_reach` | `mule-features-v2` | `int` | `all_prior` | `graph` | `nunique(2hop_accounts)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_hybrid, graph_stats |
| `graph_prior_suspicious_neighbors` | `mule-features-v2` | `int` | `strictly_prior_observed` | `graph` | `count(neighbors where observed_at <= cutoff)` | explicit null or 0 baseline | must exclude edges/observations after cutoff_ts | mule_hybrid, graph_stats |
