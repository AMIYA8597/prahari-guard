# PRAHARI Synthetic Data Dictionary

All identifiers, names, account formats, VPAs, and transactions across PRAHARI are synthetic (`Rule R16` in `AGENTS.md`). Real IFSC prefixes and personal customer data are forbidden.

---

## 1. Synthetic Conventions & Domains

| Entity Field | Synthetic Format / Rule | Examples | Storage Protection |
| --- | --- | --- | --- |
| **Bank Codes & IFSC Prefixes** | Strictly fictional 4-letter codes (`PRBA`, `PRBB`, `PRBC`, `PRHUB`, `PLATFORM`) | `PRBA0000001`, `PRBB0000002` | Public tenant code |
| **Account Identifier (`IdentifierType.ACCOUNT`)** | `<IFSC>:<account_number>` normalized strictly before blind indexing | `PRBA0000001:100000001` | AES-256-GCM at rest + HMAC-SHA256 `account_bidx` |
| **UPI VPA (`IdentifierType.VPA`)** | Lowercased trimmed `<handle>@<fictional_bank>` | `demo@prbb`, `nodal.test@prbb` | AES-256-GCM + `vpa_bidx` |
| **Mobile Number (`IdentifierType.MOBILE`)** | Synthetic `98765xxxxx` or `+9100000000xx` test numbers | `+919876500001` | AES-256-GCM + `mobile_bidx` + log `[REDACTED_MOBILE]` |
| **Customer Reference** | Synthetic CIF string (`CIF-*`) | `CIF-STD-1`, `CIF-SEN-1`, `CIF-RES-1` | Tenant-scoped lookup key |
| **Monetary Amounts** | **Integer paise (`bigint`)** exclusively (`100 paise = ₹1`) | `500000` (₹5,000), `15000000` (₹1,50,000) | Exact integer arithmetic (Rule R5) |
| **Consortium Signals** | Versioned HMAC-SHA256 network token (`network_id`, kid `c1`) | `32-byte` keyed HMAC digest | Never raw account/VPA cross-bank |
| **Timestamps & Business TZ** | UTC `timestamptz` stored; Indian policy rules applied in `Asia/Kolkata` (`IST`) | `2026-12-04T10:00:00+05:30` | Injected via `Clock` (`Rule R6`) |

---

## 2. Policy Threshold Defaults (`backend/config/policy/default_v1.yaml`)

- **Score Cutoffs**: `warn_payer_score=0.55`, `warn_payee_score=0.60`, `review_payer_score=0.90`, `review_payee_score=0.85`
- **APP Lag & Trusted Person**: `app_lag_min_paise=1000000` (₹10,000), `app_lag_seconds=3600` (1 hr), `trusted_person_min_paise=5000000` (₹50,000), `trusted_person_min_age=70`, `confirm_ttl_seconds=1800`
- **Degraded Mode Cutoff**: `degraded_allow_below_paise=1000000`
