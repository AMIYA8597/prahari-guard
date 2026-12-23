# Runbook: Zero-Downtime Key Rotation

PRAHARI prefixes ciphertexts and keyed digests with a key ID (`kid`) so old values remain readable while new writes use the promoted `kid`.

1. **Generate replacement 32-byte base64 key(s):**
   ```powershell
   uv --directory backend run python scripts/gen_keys.py
   ```
2. **Stage both keys in environment JSON:**
   - For PII encryption: keep `"k1"` alongside new `"k2"` in `PII_ENCRYPTION_KEYS`, keep `PII_ACTIVE_KID=k1`, deploy all instances so every reader understands `"k2"`.
   - For consortium HMAC (`CONSORTIUM_HMAC_KEYS` / `CONSORTIUM_ACTIVE_KID`), follow the same two-step rollout. Webhook signing secrets are per endpoint in `WEBHOOK_ENDPOINTS_JSON` (`secret_hex`); rotate by agreeing the new secret with the bank and updating that entry.
3. **Flip active key ID:** Update `PII_ACTIVE_KID=k2` (and corresponding active `kid` variables) and redeploy.
4. **Rotate machine API clients:** Issue a replacement key (`POST /v1/admin/api-clients`), update callers, then revoke the old key (`POST /v1/admin/api-clients/{id}:revoke`).
5. **Re-encrypt history:** `uv --directory backend run prahari rotate-keys --dry-run`, then without `--dry-run`. It rewraps every PII column, now including `case_notes.body_enc`, into the active `kid` and writes one audit entry per tenant.
6. **Retire old keys:** After the rotation reports `fields_rewrapped=0` on a dry run, remove retired `kid` entries.

## One-time: encrypt legacy case notes (migration 20261212130000)

Notes written before this migration are plaintext in `case_notes.body`. After `supabase db push` and deploying the new API/worker (which only write `body_enc`):

```powershell
uv --directory backend run prahari encrypt-case-notes --dry-run
uv --directory backend run prahari encrypt-case-notes
```

It runs as the worker role, encrypts each row with the tenant id as AAD, verifies the round trip, clears `body`, and audits `crypto.case_notes_encrypted` (counts only). It is idempotent; a second run reports `notes_encrypted=0`. Once every environment reports `plaintext_notes=0`, a later migration can drop `case_notes.body`.
