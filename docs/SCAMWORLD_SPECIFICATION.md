# PRAHARI — ScamWorld Simulator Specification (`scamworld-v1.1.0`)

> **Milestone 3 Deliverable** | `ai/simulation/scamworld/`

---

## 1. Purpose & Design Guarantees

ScamWorld is PRAHARI's deterministic, configurable UPI-style synthetic financial ecosystem designed to evaluate APP scam models, mule-network classifiers, heterogeneous GNNs, and drift monitors without using any real customer, bank, or IFSC data.

- **Reproducible:** `np.random.default_rng(config.seed)` produces identical `transactions_df`, `accounts_df`, and `relationships_df` across runs.
- **Fictional Namespace Only:** 4 simulated institutions (`PRBA`, `PRBB`, `PRBC`, `PRBD`) with synthetic IFSC prefixes (`PRBA0001`..`PRBD0004`) and pseudonymous account/device/mobile IDs (`SW_*`, `DEV_*`, `MOB_*`).
- **No Age-Only Bias:** 10 customer personas (`salaried_employee`, `student`, `senior_citizen_70_plus`, `kirana_merchant`, `gig_worker`, `small_business_owner`, `freelancer`, `retired_individual`, `high_freq_trader_like`, `normal_household`) drive transaction rates, ticket sizes, and IST hours via explicit `PersonaSpec` parameters. Age never determines fraud risk directly.

---

## 2. Simulated Scenarios

### Legitimate & Hard-Negative Scenarios (`normal_behaviour.py`)
- Daily persona-driven P2P/merchant flows, salary credits on salary days, festival spending spikes.
- **Hard Negatives (`HARD_NEGATIVE`):**
  - `kirana_merchant_fan_in`: High fan-in from many distinct customers followed by evening supplier settlement.
  - `business_settlement`: Periodic merchant wholesale settlements.
  - `high_value_legitimate_purchase`: High-ticket NEFT/IMPS transfers to new beneficiaries, including legitimate FD maturities (`liquidity_event_72h=True` ~15%) and legitimate household shared-device edges (`graph_generator.py`).

### APP Scam Scenarios (`scam_scenarios.py`)
- **Digital Arrest (`app_digital_arrest`):** Multi-transfer sequences across institutions with simulated coercion session telemetry (`on_active_call`, `call_duration_seconds`, `screen_share_active`, `remote_access_app`), recent liquidity events (`liquidity_event_72h`), and first-time beneficiaries.
- **Investment / Task Scam (`app_investment_*`):** Small initial payment -> small bait return credit -> escalating multi-beneficiary transfers.

### Mule Network Typologies (`mule_networks.py`)
- `FAN_IN`: Multiple unrelated senders -> single mule -> rapid consolidated exit.
- `FAN_OUT`: Single large seed -> rapid multi-destination splits across institutions.
- `SCATTER_GATHER`: Source -> intermediate mules -> consolidation -> exit.
- `DORMANT_REACTIVATED`: Long-tenure account sudden burst + `new_device` switch.
- `SLOW_AND_LOW`: Smaller tickets with 4–14 hour dwell intervals to challenge velocity-only heuristics.

---

### Shortcut removals in `scamworld-v1.1.0` (2026-12-13)
`v1.0.0` let a model separate mules from legitimate accounts on generator artefacts rather than
behaviour. Each fix is covered by `test_scamworld_removes_label_shortcuts`:

| v1.0.0 shortcut | v1.1.0 behaviour |
| --- | --- |
| Shared devices/mobiles and `RELATED_TO_ACCOUNT` edges existed only between mules (households: 35% of 12 pairs, devices only) | 10% of legit accounts form household/business pairs that share a device (65%), a mobile (45%) and get a `RELATED_TO_ACCOUNT` edge, at the same per-pair rates as mule rings |
| Mules had no everyday activity at all | Non-dormant mules transact normally at 0.5× their persona rate |
| Typologies changed `account_age_days` but not `opened_at` | `opened_at = start_ts − account_age_days` for every account |
| No legitimate account was dormant; the data started at `start_ts`, so the backend's 90-day dormancy rule could fire for everyone | 3% of accounts are legitimately dormant and reactivate inside the window (credits, often a new phone, slow partial spend: `dormant_legit_reactivation_*`, `HARD_NEGATIVE`); every non-dormant account gets 1–3 transactions in the 60 days before `start_ts` |
| Dataset manifest was written before `scamworld_config` was attached | The config (including resolved drift parameters and generator version) is passed to the ingester and is in the manifest on disk |

## 3. Label Separation & Drift Presets

- **Ground Truth vs Observed (`label_simulator.py`, `evaluation_truth.py`):**
  - `ground_truth_label` (`LEGITIMATE`, `HARD_NEGATIVE`, `APP_SCAM`, `MULE_TRANSFER`) and `is_mule_account` are strictly separated from `observed_label` (`UNREPORTED`, `SUSPECTED`, `REPORTED_FRAUD`, `CONFIRMED_MULE`, `CLEARED_GENUINE`) and `observed_at`.
- **Drift Presets (`drift_scenarios.py`):** `baseline`, `amount_smurfing` (`amount_scale=0.35`), `slow_dwell` (`dwell_scale=4.5`), and `festival_hard_negative_surge` (`hard_negative_spike_mult=2.2`).
