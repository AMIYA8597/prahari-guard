# Prahari Backend — SOP Interpretation Register (v1.0)

> Source: PRAHARI Layer 1 Backend Master Prompt Pack — Block S, Section S8.4.

## S8.4 SOP interpretation register (`docs/sop-interpretation.md`)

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
