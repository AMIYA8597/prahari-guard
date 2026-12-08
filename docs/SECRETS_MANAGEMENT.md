# PRAHARI — Secrets Management & Key Rotation Policy

## 1. Secret Storage & Source-Control Rules

- **No committed secrets (`R12`):** All runtime secrets load strictly from environment variables via `pydantic-settings` `SecretStr` (`backend/src/prahari/settings.py`):
  - `DATABASE_URL` / Postgres role passwords (never `postgres` superuser or Supabase `service_role` in API)
  - `SUPABASE_JWT_SECRET` (fallback only; JWKS asymmetric verification via `SUPABASE_JWKS_URL` preferred)
  - `PII_ENCRYPTION_KEYS` (JSON keyring `{"k1": "<base64_32B>"}`) + `PII_ACTIVE_KID`
  - `BLIND_INDEX_KEY` (32-byte base64 HMAC-SHA256 key)
  - `CONSORTIUM_HMAC_KEYS` (JSON keyring `{"c1": "<base64_32B>"}`) + `CONSORTIUM_ACTIVE_KID`
  - `API_KEY_PEPPER` (32-byte base64 HMAC pepper)
  - `CURSOR_SIGNING_KEY` (32-byte base64 HMAC pagination key)
  - `TICK_SECRET` (32-byte base64 internal cron/ticker HMAC secret)
  - `METRICS_TOKEN` (`SecretStr`)
- **Automated Secret Scanning:** `.gitleaks.toml` (Gitleaks in CI) + `.pre-commit-config.yaml` + `.secrets.baseline` (`detect-secrets`). `.env` is gitignored and only sanitized `.env.example` templates are committed.

## 2. Cryptographic Constructions & Log Protection

- **At-rest PII & explanation encryption:** `AesGcmKeyring` (AES-256-GCM with fresh 96-bit random nonce per encryption, `kid` header prefix, and `tenant_id` AAD binding where applicable).
- **API client secrets:** Key identifier (`prk_<env>_<8hex>_<32random>`) stored as salted HMAC hash (`key_hash`); per-client HMAC signing secret stored AES-256-GCM encrypted in `signing_secret_enc`.
- **Log scrubbing:** `SENSITIVE_FIELD_NAMES` and `redact_text()` in `backend/src/prahari/core/logging.py` automatically mask `access_token`, `refresh_token`, `jwt`, `bearer`, `cookie`, `signing_secret_b64`, `api_key_pepper`, `pii_encryption_keys`, `pan`, `aadhaar`, `eyJ...` JWTs, `prk_...` API keys, emails, VPAs, mobile numbers, and long numeric sequences.

## 3. Rotation Procedure

1. **Keyring Rotation (`PII_ENCRYPTION_KEYS`, `CONSORTIUM_HMAC_KEYS`):** Add new `kid` (e.g. `k2`) alongside existing `k1` in environment, switch `PII_ACTIVE_KID=k2`, restart service, re-encrypt legacy rows, then remove `k1`.
2. **JWT / HMAC Key Rotation (`TICK_SECRET`, `API_KEY_PEPPER`, `SUPABASE_JWKS_URL`):** JWKS key rotation via Supabase Auth (`kid` change) is supported dynamically with unknown-`kid` refresh throttling (`3` refreshes per `30`s window).
