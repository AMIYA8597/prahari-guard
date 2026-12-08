# PRAHARI — Final Supply Chain & Secret Scanning Report (`Milestone 6`)

**Verification Date**: 2026-12-05 (Asia/Kolkata)

---

## 1. Static Analysis (SAST)

| Scope | Command | Result | Classification |
| --- | --- | --- | --- |
| **Backend (`backend/src`)** | `Set-Location backend; uv run bandit -r src -q` | Exit `0` (`0` reported issues; intentional synthetic annotations noted) | **PASS** |
| **AI/ML (`ai/`)** | `Set-Location ai; uv run --no-sync bandit -r . -x ./.venv,./tests -q` | Exit `0` (`0` reported issues; confirms zero unsafe `pickle.load`/untrusted deserialization in AI code) | **PASS** |
| **Frontend Type/Lint** | `Set-Location web; npm run check` | `0` TypeScript errors, `0` ESLint warnings (`eslint . --max-warnings=0`) | **PASS** |

---

## 2. Secrets Scanning (`Gitleaks`)

| Scan Target | Command | Outcome | Findings Review | Classification |
| --- | --- | --- | --- | --- |
| **Git Commit History** | `gitleaks git --verbose --no-banner` | Exit `0`, `17` commits (`2.42 MB`) scanned | `no leaks found` | **PASS** |
| **Uncommitted Working-Tree Source Dirs** | `gitleaks dir <dir> --config .gitleaks.toml --no-banner -v` (`backend\src`, `backend\tests`, `backend\config`, `backend\scripts`, `ai\*`, `web\src`, `web\tests`, `web\e2e`, `scripts`, `supabase`, `docs`) | Exit `0` overall; `3` hits flagged (`2` in `backend\tests`, `1` in `web\src`) | 1. `backend/tests/security/test_audit_privacy.py:23`: synthetic unit-test JWT `"eyJhbGciOiJIUzI1NiJ9..."`<br>2. `backend/tests/security/test_pentest_scenarios.py:37`: synthetic HMAC test constant `_PT_SECRET` (`# pragma allowlist secret`)<br>3. `web/src/app/(protected)/dashboard/admin/users/page.tsx:101`: property access `res.signing_secret_b64` (false positive)<br>**Zero real credentials found.** | **PASS (3 verified false positives / test constants)** |

---

## 3. Software Bill of Materials (CycloneDX SBOM)

- **Artifact preserved**: `evidence/sbom.cdx.json` (Part 5 baseline: **`1,131`** components).
- **Part 6 regenerated artifact**: `evidence/part6_sbom.cdx.json` via `backend\.venv\Scripts\python.exe scripts/generate_sbom.py evidence/part6_sbom.cdx.json` (**`1,148`** components).
- **Exact Component Delta (`scripts/generate_sbom.py` comparison)**:
  - **Removed (`17`)**: `next@15.5.29`, `eslint-config-next@15.5.29`, `@next/env@15.5.29`, `@next/eslint-plugin-next@15.5.29`, all `@next/swc-*@15.5.29` platform packages, `postcss@8.4.31`, `zod@3.25.76`, `@rushstack/eslint-patch@1.16.1`, `@swc/helpers@0.5.15`, `eslint-plugin-react-hooks@5.2.0`.
  - **Added (`34`)**: `next@16.5.0`, `eslint-config-next@16.5.0`, `zod@4.6.7`, `@next/env@16.5.0`, `@next/eslint-plugin-next@16.5.0`, `@next/swc-*@16.5.0`, `@next/safe-image-optimization*@0.0.5`, `@eslint-community/eslint-utils@4.9.1`, updated flat-config transitive packages.
- **Note on duplicate baseline file**: `docs/sbom.cdx.json` remains stale (`Part 5` artifact copy noted in `PART6_BASELINE_AUDIT.md`); canonical SBOM evidence is `evidence/part6_sbom.cdx.json`.

---

## 4. Model Artifact Integrity (`ai/artifacts/manifests/*.json`)

Verified SHA-256 checksums match disk bytes cleanly (M4) and tampered `.onnx` binaries fail closed with `ONNX artifact checksum mismatch` (M6).
