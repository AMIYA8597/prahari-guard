# Runbook: Backup, Restore & Audit Integrity Recovery

1. **Database Backup & Partition Maintenance:**
   - Ensure upcoming monthly partitions exist ahead of month boundaries:
     ```powershell
     uv --directory backend run prahari partitions ensure --months 2
     ```
   - Export point-in-time Postgres dumps via Supabase Dashboard backups before schema migrations.
2. **Audit Log Verification (T-AUD-01):**
   - Run cryptographic hash-chain check for each tenant and platform:
     ```powershell
     uv --directory backend run prahari verify-audit --tenant PRBA
     uv --directory backend run prahari verify-audit
     ```
   - Or invoke `POST /v1/audit:verify` with `audit:read` permission.
   - Any non-zero exit code (`broken_at_seq=<n>`) indicates an unexpected gap or direct SQL tampering — escalate immediately under [Incident Runbook](incident.md).
