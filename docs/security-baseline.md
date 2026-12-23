# Prahari Backend — Security Baseline (v1.0)

> Source: PRAHARI Layer 1 Backend Master Prompt Pack — Block S, Section S11.

## S11. Security baseline (Layer 1; Layer 4 deepens)

1. **Authentication:** Supabase JWT verified against JWKS (cache 10 min, refresh on unknown `kid`), checking `iss`, `aud=authenticated`, `exp`, `nbf`, algorithm allowlist; HS256 legacy secret only if configured. Roles come from `memberships`, **never** from `user_metadata` (user-editable).
2. **Machine auth:** S9.18; keys hashed with a server pepper; signing secrets encrypted; rotation by creating a new client and revoking the old.
3. **Authorisation:** permission check per route + tenant scoping + RLS; 404 for cross-tenant objects; maker-checker on holds (account scope), policies, STR approval.
4. **Database:** dedicated login roles with RLS forced; no `service_role` in the API; schema not exposed via PostgREST; append-only triggers; `search_path=''` on security-definer functions.
5. **Input handling:** strict Pydantic models (`extra="forbid"`, lengths, ranges, regexes); body size limit 1 MB (5 MB for batch) (no separate JSON nesting-depth limit is enforced); no user-controlled template rendering; sandboxed Jinja.
6. **Secrets:** `SecretStr`; `.env` git-ignored; `.env.example` with placeholders; detect-secrets pre-commit + gitleaks in CI; Vault for DB-side secrets.
7. **Crypto:** AES-256-GCM with random 96-bit nonces and key IDs (rotation-ready); HMAC-SHA256 blind indexes with a separate key; consortium key held only by the hub configuration; all comparisons constant-time.
8. **Transport and headers:** HTTPS only outside dev; HSTS, `X-Content-Type-Options`, `Referrer-Policy`, `Cache-Control: no-store` on API responses; strict CORS allowlist (the Layer 3 origin only).
9. **Abuse controls:** rate limiting (S9.16); idempotency; replay protection; SSRF guard for webhooks.
10. **Logging:** structured, PII-redacted (mobile numbers, account numbers, emails, names, VPAs matched by regex and by field name), request IDs, no secrets, no request bodies at INFO.
11. **Dependencies:** `uv.lock` pinned; `pip-audit` and Dependabot; container runs as non-root with a read-only filesystem where the host allows.
12. **Data protection:** synthetic data only; DPDP-aligned purpose tags in docs; retention jobs; encryption of free text from customers.
