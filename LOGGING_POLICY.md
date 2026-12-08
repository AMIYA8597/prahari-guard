# PRAHARI Logging Policy

- **Format**: Single-line UTC JSON rendered by `structlog.processors.JSONRenderer()`.
- **Mandatory Redaction**: `redact_pii_processor` runs immediately before JSON serialization in `configure_logging()` (`backend/src/prahari/core/logging.py`). Logging PII or raw secrets in plain text violates Rule R13 and fails `test_structlog_pii_redactor_strips_secrets_and_personal_data`.

---

## 1. Context Fields Automatically Bound per Request

| Field | Source | Lifecycle |
| --- | --- | --- |
| `ts` | `structlog.processors.TimeStamper(fmt="iso", utc=True)` | Added on every log event |
| `level` | `structlog.stdlib.add_log_level` | Added on every log event |
| `request_id` | `RequestIdMiddleware` (`X-Request-Id` or UUIDv7) | Bound per request, cleared in `finally` |
| `tenant_code` | Auth dependency via `bind_log_context(tenant_code=...)` | Bound after auth resolution |
| `principal_type` | Auth dependency via `bind_log_context(principal_type=...)` | Bound after auth resolution (`USER` / `API_CLIENT`) |

---

## 2. Redacted Sensitive Field Names (`SENSITIVE_FIELD_NAMES`)

Values under any matching key (case-insensitive, top-level or nested dict) are replaced with `"[REDACTED]"`:

`mobile`, `phone`, `contact_mobile`, `email`, `full_name`, `contact_name`, `name`, `account_number`, `vpa`, `payee_vpa`, `narrative`, `justification`, `explanation`, `password`, `secret`, `signing_secret`, `api_key`, `token`, `authorization`, `access_token`, `refresh_token`, `jwt`, `bearer`, `cookie`, `signing_secret_b64`, `api_key_pepper`, `pii_encryption_keys`, `pan`, `aadhaar`, `x-api-key`, `x-prahari-signature`.

---

## 3. Regex Scrubbing Inside Free-Text Fields (`redact_text`)

Any remaining string values across log events are scrubbed with regex patterns for:
- JWTs -> `[REDACTED_JWT]`
- PRAHARI API keys (`prk_live_*` / `prk_test_*`) -> `[REDACTED_API_KEY]`
- Bearer headers -> `Bearer [REDACTED_TOKEN]`
- Indian PAN -> `[REDACTED_PAN]`
- Email addresses -> `[REDACTED_EMAIL]`
- UPI VPAs -> `[REDACTED_VPA]`
- Indian mobile numbers -> `[REDACTED_MOBILE]`
- Long digit sequences (9–18 digits, covering account numbers) -> `[REDACTED_DIGITS]`
