# Prahari Backend — Domain Rules (v1.0)

> Source: PRAHARI Layer 1 Backend Master Prompt Pack — Block S, Section S8.

## S8. Domain rules

### S8.1 Payment intervention state machine

Initial state is derived from the decision's `action` and `obligations`:

| Action / obligations | Initial state | Deadline set |
| --- | --- | --- |
| `ALLOW`, `WARN` | `APPROVED` | — |
| `DELAY` only | `DELAYED` | `release_at = decided_at + delay_seconds` |
| `TRUSTED_CONFIRM` (± `DELAY`) | `AWAITING_TRUSTED_CONFIRMATION` | `confirm_expires_at = decided_at + confirm_ttl` |
| `HOLD_FOR_REVIEW` | `UNDER_REVIEW` | case SLA |
| `DECLINE` | `DECLINED` (terminal) | — |

| From | Event | Guard | To | Side effects |
| --- | --- | --- | --- | --- |
| `DELAYED` | `customer_cancel` | now < `release_at` | `CANCELLED` | notice `PAYMENT_CANCELLED` |
| `DELAYED` | `deadline_release` | now ≥ `release_at` | `APPROVED` | webhook `payment.released` |
| `AWAITING_TRUSTED_CONFIRMATION` | `trusted_confirm` | not expired; confirmer = effective trusted contact | `DELAYED` if DELAY obligation else `APPROVED` | event |
| `AWAITING_TRUSTED_CONFIRMATION` | `trusted_reject` | not expired | `DECLINED` | notice to customer |
| `AWAITING_TRUSTED_CONFIRMATION` | `deadline_expire` | now ≥ `confirm_expires_at` | `EXPIRED` | notice |
| `UNDER_REVIEW` | `analyst_release` | permission `payments:review` | `APPROVED` | webhook |
| `UNDER_REVIEW` | `analyst_decline` | permission `payments:review` | `DECLINED` | webhook + notice |
| `APPROVED` | `outcome_executed` | — | `EXECUTED` (terminal) | update online counters, payee edge |
| `APPROVED` | `outcome_failed` | — | `FAILED` (terminal) | — |

Any other (state, event) pair raises `InvalidTransition` → HTTP `409 invalid_state_transition`. Terminal states: `DECLINED`, `CANCELLED`, `EXPIRED`, `EXECUTED`, `FAILED`.

### S8.2 SOP hold state machine

**States:** `PROPOSED` → `PENDING_SECOND_APPROVAL` (account scope only) → `ACTIVE_AWAITING_EXPLANATION` → `UNDER_REVIEW` → `CONTINUED_REPORTED` | `LEA_DIRECTED` → terminal `RELEASED` | `AUTO_RELEASED`; also `REJECTED_PROPOSAL` (terminal).

**Day counting (default `CALENDAR_DAYS_IST`, configurable):** the hold date is day 0 in IST.
- `eod_ist(d)` = 23:59:59.999 IST on calendar date `d`; `sod_ist(d)` = 00:00 IST on `d`.
- `deadline(start, n) = eod_ist(date_ist(start) + n days)`.
- Alternative mode `ELAPSED_24H`: `deadline(start, n) = start + n × 24h`.

**Deadline formulas (t0 = `placed_at`):**

| Deadline | Formula | Config key |
| --- | --- | --- |
| Notice of hold | `t0 + digital_sla_minutes` if digital contact, else `eod_ist(date_ist(t0) + 1)` | `notify.*` |
| Explanation window ends | `deadline(t0, 20)` | `explanation_window_days` |
| Decision due (explanation received at te ≤ window) | `deadline(te, 10)` | `decision_after_explanation_days` |
| Decision due (no explanation) | `deadline(t0, 30)` | `decision_without_explanation_days` |
| Decision notice | same rule as the hold notice, from `decided_at` | `notify.*` |
| Auto-release after continuation (reference date r = `decided_at` of CONTINUE_AND_REPORT) | `min(sod_ist(date_ist(r) + 31), max_expiry)` | `auto_release_on_day` |
| Maximum expiry | `deadline(t0, 60)` | `max_hold_days` |
| Retention until | `max(date_ist(t0) + 5 years, account.closed_at + 10 years if closed)` | `retention.*` (see I-07) |

**Transitions:**

| From | Event | Guards | To | Effects |
| --- | --- | --- | --- | --- |
| — | `propose` | account active & not excluded type; AMOUNT ⇒ requested amount ≥ ₹1,000, effective amount = min(requested, current balance) per I-08, reject if the effective amount < ₹1,000; ACCOUNT ⇒ justification ≥ 80 chars; ≤ 1 non-terminal ACCOUNT hold per account | `PROPOSED` | event + audit |
| `PROPOSED` | `approve` | approver has `holds:approve`; approver ≠ proposer | AMOUNT → `ACTIVE_AWAITING_EXPLANATION`; ACCOUNT → `PENDING_SECOND_APPROVAL` | AMOUNT: set t0 and all deadlines, queue hold notice |
| `PENDING_SECOND_APPROVAL` | `second_approve` | role `COMPLIANCE_OFFICER`; distinct from proposer and first approver | `ACTIVE_AWAITING_EXPLANATION` | set t0, deadlines, queue notice |
| `PROPOSED` / `PENDING_SECOND_APPROVAL` | `reject` | approver permission | `REJECTED_PROPOSAL` | — |
| `ACTIVE_AWAITING_EXPLANATION` | `explanation_received` | — | `UNDER_REVIEW` | decision_due = deadline(te, 10) if on time; late → see I-03 |
| `ACTIVE_AWAITING_EXPLANATION` | `deadline_explanation_window` | now ≥ explanation_due | `UNDER_REVIEW` | decision_due = deadline(t0, 30) |
| `UNDER_REVIEW` / `ACTIVE_AWAITING_EXPLANATION` | `decide(REMOVE)` | `holds:decide` | `RELEASED` | decision notice; consortium signal `RELEASED_GENUINE` if confirmed genuine |
| same | `decide(CONTINUE_AND_REPORT)` | `holds:decide`; NCRP report draft created | `CONTINUED_REPORTED` | r = decided_at; auto_release_at; decision notice; STR check job |
| same, `CONTINUED_REPORTED` | `lea_instruction(CONTINUE_HOLD/HOLD_ACCOUNT)` | valid instruction recorded | `LEA_DIRECTED` | SOP timers suspended; follow `valid_until` |
| any active | `lea_instruction(RELEASE)` | — | `RELEASED` | notice |
| `UNDER_REVIEW` | `deadline_decision_missed` | now ≥ decision_due | stays `UNDER_REVIEW` + breach `DECISION_LATE` (see I-05) | escalate to nodal officer |
| `CONTINUED_REPORTED` | `deadline_auto_release` | now ≥ auto_release_at and no LEA instruction | `AUTO_RELEASED` | notice `HOLD_AUTO_RELEASED` |
| any active | `deadline_max_expiry` | now ≥ max_expiry and no LEA instruction | `AUTO_RELEASED` | breach `HOLD_EXCEEDED_MAX` if reached by this path |
| `LEA_DIRECTED` | `lea_valid_until_passed` | — | `RELEASED` unless renewed | notice |

**Invariants (property-tested):**
1. Without an LEA instruction, no hold remains active past `max_expiry_at`.
2. Every hold that becomes active gets exactly one hold notice, due per the notice rule.
3. Terminal states accept no further events.
4. An ACCOUNT hold never becomes active without two distinct approvers, one with `COMPLIANCE_OFFICER`.
5. `next_deadline_at` always equals the earliest pending deadline for the current state (or null in terminal states).
6. Effective times of sweeper-driven transitions equal the deadline that triggered them, not the sweeper's run time.

### S8.3 Policy DSL

**Document shape (YAML in `config/policy/`, stored as JSON in `policies.content`):**

```yaml
policy_version: "2026.12.0"
description: "Default policy aligned with RBI APP discussion-paper options; thresholds are demo heuristics"
thresholds:
  warn_payer_score: 0.55
  warn_payee_score: 0.60
  review_payer_score: 0.90
  review_payee_score: 0.85
  app_lag_min_paise: 1000000          # ₹10,000 — RBI DP option 1
  app_lag_seconds: 3600
  trusted_person_min_paise: 5000000   # above ₹50,000 — RBI DP option 2
  trusted_person_min_age: 70
  confirm_ttl_seconds: 1800
  degraded_allow_below_paise: 1000000
rules:
  - id: R001_KILL_SWITCH
    when: { fact: customer.kill_switch_on, op: eq, value: true }
    then: { action: DECLINE, reasons: [CUSTOMER_KILL_SWITCH] }
  - id: R002_PAYEE_CONFIRMED_OR_REVOKED
    when: { any: [ { fact: payee.consortium_level, op: eq, value: CONFIRMED_MULE },
                   { fact: payee.revoked_mobile,   op: eq, value: true } ] }
    then: { action: HOLD_FOR_REVIEW, reasons: [PAYEE_CONSORTIUM_CONFIRMED] }
  - id: R003_HIGH_COMBINED_RISK
    when: { all: [ { fact: payer.score, op: gte, value: $review_payer_score },
                   { fact: payee.score, op: gte, value: $review_payee_score } ] }
    then: { action: HOLD_FOR_REVIEW, reasons: [HIGH_COMBINED_RISK] }
  - id: R004_TRUSTED_PERSON
    when: { all: [ { any: [ { fact: customer.age_years, op: gte, value: $trusted_person_min_age },
                            { fact: customer.is_pwd,    op: eq,  value: true } ] },
                   { fact: txn.amount_paise,     op: gt, value: $trusted_person_min_paise },
                   { fact: txn.is_app_transfer,  op: eq, value: true },
                   { fact: payee.whitelisted_effective, op: eq, value: false } ] }
    then: { obligation: TRUSTED_CONFIRM, reasons: [TRUSTED_PERSON_REQUIRED] }
  - id: R005_APP_LAG
    when: { all: [ { fact: txn.amount_paise,    op: gte, value: $app_lag_min_paise },
                   { fact: txn.is_app_transfer, op: eq,  value: true },
                   { fact: payee.account_type_class, op: in, value: [INDIVIDUAL, SOLE_PROPRIETORSHIP, PARTNERSHIP, UNKNOWN] },
                   { fact: payee.whitelisted_effective, op: eq, value: false } ] }
    then: { obligation: DELAY, delay_seconds: $app_lag_seconds, reasons: [RBI_APP_LAG] }
  - id: R006_WARN
    when: { any: [ { fact: payer.score, op: gte, value: $warn_payer_score },
                   { fact: payee.score, op: gte, value: $warn_payee_score } ] }
    then: { obligation: WARN, reasons_from: model_top_reasons }
degraded:
  allow_below_paise: $degraded_allow_below_paise
  else_action: HOLD_FOR_REVIEW
```

**Grammar:** condition = `{fact, op, value}` | `{all: [cond…]}` | `{any: [cond…]}` | `{not: cond}`. Operators: `eq, ne, gt, gte, lt, lte, in, not_in, between, is_null, is_not_null`. `$name` resolves from `thresholds` at load time; unresolved names fail validation.

**Facts registry (typed; unknown facts fail validation):**
`txn.amount_paise:int`, `txn.rail:str`, `txn.is_app_transfer:bool`, `txn.hour_ist:int`, `txn.channel:str`,
`customer.age_years:int|null`, `customer.is_pwd:bool`, `customer.kill_switch_on:bool`, `customer.has_effective_trusted_contact:bool`,
`payer.score:float`, `payer.first_time_payee:bool`, `payer.out_count_1h:int`, `payer.out_sum_24h_paise:int`, `payer.new_payees_7d:int`, `payer.amount_z:float|null`, `payer.liquidity_event_72h:bool`, `payer.on_active_call:bool`, `payer.screen_share_active:bool`, `payer.remote_access_app:bool`, `payer.new_device:bool`,
`payee.score:float`, `payee.consortium_level:str|null`, `payee.mobile_risk_level:str|null`, `payee.revoked_mobile:bool`, `payee.account_age_days:int|null`, `payee.whitelisted_effective:bool`, `payee.account_type_class:str`, `payee.verified_merchant:bool`,
`system.degraded:bool`.

**Semantics:** comparisons against `null` are false except `is_null`. All rules are evaluated (no short-circuit across rules) so every reason is captured. Final `action` = highest precedence among rule actions and obligation-implied actions. Precedence: `DECLINE > HOLD_FOR_REVIEW > TRUSTED_CONFIRM > DELAY > WARN > ALLOW`. `obligations` = set of all fired obligations (so a payment may need trusted confirmation **and** a one-hour lag). Reasons are de-duplicated and ordered by rule order, then model contribution. If `TRUSTED_CONFIRM` fires but `customer.has_effective_trusted_contact` is false, replace it with `DELAY` + `WARN` and add `TRUSTED_CONTACT_UNAVAILABLE`. The evaluator never uses `eval`, `exec` or dynamic imports.

**Lifecycle:** `DRAFT` → `PENDING_APPROVAL` (requires a stored replay simulation over the last N days of decisions showing action deltas) → `ACTIVE` (approved by a second `BANK_ADMIN`) or `SHADOW` (evaluated alongside the active policy; differences logged). One active policy per tenant; rollback = activate the previous version.

### S8.4 SOP interpretation register (`docs/sop-interpretation.md`)

| ID | Question | Options | Default (config key) | Reason |
| --- | --- | --- | --- | --- |
| I-01 | How are "days" counted? | Calendar days in IST with end-of-day deadlines; or elapsed 24-hour periods | `CALENDAR_DAYS_IST` (`day_counting`) | Matches how banks run daily operations; more customer-friendly |
| I-02 | What does "immediately" mean for digital notices? | A fixed SLA | 5 minutes (`notify.digital_sla_minutes`) | Measurable; breach recorded beyond it |
| I-03 | Explanation received after day 20? | Reject; or accept as information without moving the day-30 decision deadline | Accept as information, mark `late=true` (`late_explanation_policy`) | Avoids ignoring exculpatory evidence |
| I-04 | Reference date for the 30-day continuation window | Decision date; or NCRP report date | `decided_at` of `CONTINUE_AND_REPORT` (`reference_date_source`) | Earliest, customer-protective |
| I-05 | Bank misses its decision deadline | Auto-release; or stay under review with a breach | Stay under review, record `DECISION_LATE`, escalate; the 60-day cap still applies (`missed_decision_policy`) | Auto-release on an internal miss could free a real mule; the breach is visible to audit |
| I-06 | "Remove on day 31" exact time | Start of day 31 IST; or end of day 30 | Start of day 31 IST (`auto_release_on_day`) | Literal reading |
| I-07 | Retention: "5 years from hold date or 10 years from closure" | Earlier; later | Later of the two (`retention.rule = MAX`) | Conservative |
| I-08 | Amount-level hold larger than current balance | Allow; cap at balance | Cap at current balance; remainder tracked as "unrecovered" | A hold cannot freeze money not present |
| I-09 | Multiple suspected credits into one account | One hold each; or merged | One amount-level hold per linked credit set, merge only by analyst action | Clear audit trail |
| I-10 | Account-level hold approvals | One approver; two | Two distinct approvers, second with compliance role (`account_level.*`) | "Last resort and exceptional" warrants four-eyes |

Every one of these is a configuration value with a test. Changing a default requires an ADR and Amiya's approval.

### S8.5 SOP configuration file (`backend/config/sop/rbi_draft_2026_09_11.yaml`)

```yaml
sop_version: "RBI-KYC-AMEND-DRAFT-2026-09-11"
source_url: "https://www.rbi.org.in/scripts/bs_viewcontent.aspx?Id=5170"
status: DRAFT
implement_by: "2027-04-01"
min_amount_paise: 100000
excluded_account_types: [NODAL, POOL, ESCROW, SPECIAL_PURPOSE]
day_counting: CALENDAR_DAYS_IST
timezone: Asia/Kolkata
notify:
  digital_sla_minutes: 5
  non_digital: END_OF_NEXT_DAY
explanation_window_days: 20
decision_after_explanation_days: 10
decision_without_explanation_days: 30
continuation_wait_days: 30
auto_release_on_day: 31
max_hold_days: 60
reference_date_source: CONTINUE_DECISION_AT
late_explanation_policy: ACCEPT_AS_INFORMATION
missed_decision_policy: BREACH_AND_ESCALATE
account_level:
  requires_second_approval: true
  second_approver_role: COMPLIANCE_OFFICER
  min_justification_chars: 80
retention:
  years_from_hold: 5
  years_from_account_closure: 10
  rule: MAX
grievance_resolution_days: 30
str_required_when_mule_established: true
str_check_after_days: 7          # demo internal control; verify the statutory STR timeline with current FIU-IND guidance
```

### S8.6 Reason codes (stable identifiers; user-facing text lives in templates)

| Code | Side | Meaning |
| --- | --- | --- |
| `FIRST_TIME_PAYEE` | payer | No prior successful payment to this payee |
| `AMOUNT_SPIKE` | payer | Amount z-score ≥ 3 vs the payer's log-amount history |
| `HIGH_VELOCITY_1H` | payer | Unusual number of outgoing payments in the last hour |
| `CUMULATIVE_OUTFLOW_24H` | payer | 24-hour outflow far above the payer's norm |
| `MANY_NEW_PAYEES_7D` | payer | Several new payees in seven days |
| `LIQUIDITY_EVENT_72H` | payer | FD/RD broken, loan top-up or similar within 72 hours |
| `ON_ACTIVE_CALL` | payer | Payment made during an ongoing phone call |
| `SCREEN_SHARE_ACTIVE` | payer | Screen sharing active during payment |
| `REMOTE_ACCESS_APP` | payer | Remote-access app present on device |
| `NEW_DEVICE` | payer | First use of this device |
| `NIGHT_TIME` | payer | Payment between 23:00 and 05:00 IST |
| `SENIOR_HIGH_VALUE` | payer | Customer 70+ making a high-value transfer |
| `DECLARED_PROFILE_MISMATCH` | payee | Credits far above declared expected monthly credit |
| `PAYEE_ACCOUNT_YOUNG` | payee | Beneficiary account opened recently |
| `PAYEE_FAN_IN_HIGH` | payee | Many distinct payers in 24 hours |
| `PAYEE_MULTI_BANK_FAN_IN` | payee | Payers from many different banks |
| `PAYEE_PASS_THROUGH_FAST` | payee | Most inflow leaves within an hour |
| `PAYEE_SHORT_DWELL` | payee | Median dwell time of funds is very short |
| `PAYEE_DORMANT_REACTIVATED` | payee | Dormant account suddenly active |
| `PAYEE_MULE_SCORE_HIGH` | payee | Local mule score above threshold |
| `PAYEE_CONSORTIUM_SUSPECT` | payee | Consortium marks identifier as suspect |
| `PAYEE_CONSORTIUM_CONFIRMED` | payee | Consortium marks identifier as confirmed mule |
| `PAYEE_MOBILE_RISK_HIGH` / `_VERY_HIGH` | payee | Linked mobile flagged by a risk feed |
| `HIGH_COMBINED_RISK` | policy | Both payer and payee risk high |
| `RBI_APP_LAG` | policy | One-hour lag applied (DP option 1) |
| `TRUSTED_PERSON_REQUIRED` | policy | Trusted-person confirmation needed (DP option 2) |
| `TRUSTED_CONTACT_UNAVAILABLE` | policy | Eligible but no effective trusted contact |
| `CUSTOMER_KILL_SWITCH` | policy | Customer disabled digital payments (DP option 4) |
| `DEGRADED_MODE` | system | Decision made with reduced features |
| `TRACE_RECOMMENDATION` | holds | Hold proposed from a golden-hour trace recommendation |
| `ANALYST_JUDGEMENT` | holds | Hold proposed manually by an analyst with written justification |

### S8.7 Notice templates (`backend/config/notices/`)

Each template file is `<TEMPLATE_ID>.<lang>.<channel>.j2` with front-matter `version`, `review_status` (`APPROVED` for English authored by the team; `NEEDS_NATIVE_REVIEW` for Hindi and Bengali drafts until a native speaker reviews them). Rendering uses Jinja2 `SandboxedEnvironment` with `StrictUndefined`.

| Template ID | Trigger | Required variables (SOP-mandated in bold) |
| --- | --- | --- |
| `HOLD_PLACED_AMOUNT` / `HOLD_PLACED_ACCOUNT` | hold active | **reason**, **how to get the hold removed (explanation within 20 days)**, **nodal officer contact**, amount, account (masked), hold reference |
| `HOLD_DECISION_REMOVED` | REMOVE | reference, date |
| `HOLD_DECISION_CONTINUED` | CONTINUE_AND_REPORT | **reason**, NCRP reporting, expected maximum date, officer contact |
| `HOLD_AUTO_RELEASED` | auto-release | reference |
| `HOLD_LEA_DIRECTED` | LEA instruction | authority reference |
| `PAYMENT_DELAYED` | DELAY | release time, how to cancel, 1930 helpline |
| `TRUSTED_CONFIRM_REQUEST` | TRUSTED_CONFIRM (to trusted contact) | masked customer name, amount, expiry |
| `SCAM_WARNING_ON_CALL` / `SCAM_WARNING_INVESTMENT` / `SCAM_WARNING_NEW_PAYEE` | WARN by top reason | 1930 helpline, plain-language advice |
| `KILL_SWITCH_CHANGED`, `TRUSTED_CONTACT_CHANGED` | customer controls | effective time (cooling period) |

Account numbers are always masked (last 4 digits). Templates never include full PII beyond what the notice requires.

### S8.8 Alerts and cases

- Alert dedupe key: `<kind>:<subject_account_id or decision_id>:<IST date>`; repeated triggers on the same day update the existing alert's score and reasons instead of creating a new one.
- Alert → case linking: an open case for the same subject account absorbs the alert; otherwise a new case is created with priority from severity (`CRITICAL`=1 … `LOW`=4) and SLA from config (P1: 2 h, P2: 8 h, P3: 24 h, P4: 72 h).
- Case closure as `CLOSED_CONFIRMED` for a `MULE_SUSPECT` requires a linked STR draft (status ≥ `READY`) or creates an `STR_MISSING_FOR_CONFIRMED_MULE` breach after `str_check_after_days`.
