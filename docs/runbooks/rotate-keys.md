# Runbook: Zero-Downtime Key Rotation

PRAHARI prefixes ciphertexts and keyed digests with a key ID (`kid`) so old values remain readable while new writes use the promoted `kid`.

1. **Generate replacement 32-byte base64 key(s):**
   ```powershell
   uv --directory backend run python scripts/gen_keys.py
   ```
2. **Stage both keys in environment JSON:**
   - For PII encryption: keep `"k1"` alongside new `"k2"` in `PII_ENCRYPTION_KEYS`, keep `PII_ACTIVE_KID=k1`, deploy all instances so every reader understands `"k2"`.
   - For consortium HMAC (`CONSORTIUM_HMAC_KEYS` / `CONSORTIUM_ACTIVE_KID`), webhook signing (`WEBHOOK_SIGNING_KEYS` / `WEBHOOK_ACTIVE_KID`), follow the same two-step rollout.
3. **Flip active key ID:** Update `PII_ACTIVE_KID=k2` (and corresponding active `kid` variables) and redeploy.
4. **Rotate machine API clients:** Issue a replacement key (`POST /v1/admin/api-clients`), update callers, then revoke the old key (`POST /v1/admin/api-clients/{id}:revoke`).
5. **Retire old keys:** After retention/re-encryption completes (Layer 4 automation), remove retired `kid` entries.
