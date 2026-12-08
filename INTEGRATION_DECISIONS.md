# PRAHARI — Integration Decisions Register

**Milestone 0 Baseline**: 2026-12-05

This register records architectural decisions governing how Parts 1, 2, 3, and 4 integrate cleanly without rewriting the existing codebase or breaking `AGENTS.md` rules.

---

## ID-01: Unified Backend API + In-Process Optional AI Runtime Bridge
- **Decision**: Keep `backend/` (FastAPI + SQLAlchemy 2.0 Core) as the single authoritative HTTP API server. Integrate `ai/` models (`LocalPayerRiskProvider` / ONNX + SHAP) and `GroundedInvestigatorAgent` into `backend/` behind clean `ports/` interfaces (`PayerModelPort` / optional runtime loader) selectable via configuration (`PAYER_MODEL_PROVIDER=yaml|onnx`, `INVESTIGATOR_PROVIDER=grounded|fallback`).
- **Rationale**:
  - Preserves hexagonal architecture (`R17`): `domain/` remains pure Python; `backend/` tests pass standalone even without `onnxruntime` / `torch` loaded, while full runtime integration uses real Part 2 ONNX artifacts and LangGraph citation validation.
  - Avoids introducing unrequested microservice hops, extra deployment containers, or extra auth surface on free-tier hosting.

## ID-02: Preserve Single-Origin BFF Cookie Session Pattern (`web/` -> `backend/`)
- **Decision**: Maintain Next.js Route Handlers (`/api/auth/session`, `/api/proxy/[...path]`) as the sole browser-to-backend boundary. JWTs stay strictly inside `httpOnly` SameSite=Lax cookies and are never stored in `localStorage` or browser JS memory.
- **Local HTTP Preview Decision**: Cookie `secure` attribute must evaluate transport security (`request.nextUrl.protocol === "https:" || request.headers.get("x-forwarded-proto") === "https"` unless explicitly forced in production HTTPS) so `npm run start` over `http://localhost:3010` works during Playwright E2E and local demos without weakening HTTPS production security.

## ID-03: Schema-Neutral API Completion Over Existing 49-Table Database Schema
- **Decision**: Reconcile missing Part 1 endpoints (`GET /v1/alerts/{id}`, `POST /v1/cases`, `GET /v1/traces`, `GET /v1/investigator/cases/{id}/drafts`, `POST /v1/investigator/cases/{id}/drafts:generate`, `GET /v1/reports/{str,ncrp}`, `GET /v1/dashboard/summary`, `GET /v1/accounts`, `GET /v1/me/tenants`, `GET /v1/admin/tenants`) against the **existing** 16 SQL migrations and 49 tables in `adapters/db/tables.py`, rather than altering applied migrations (`R10`).
- **Rationale**: Ensures 100% SQL-migration ↔ SQLAlchemy-metadata parity (`test_db_metadata.py`) and zero risk of breaking existing schema/RLS tests.

## ID-04: Portable Relative Paths for AI Artifacts & JSON-Only Calibrators
- **Decision**: Resolve `ai/artifacts/manifests/*.manifest.json` file references relative to `AI_ROOT` (`Path(__file__).resolve().parents[1]`) whenever stored absolute paths do not exist on the host filesystem, and keep JSON-only calibrators (`*.json`, no `.pkl` deserialization) enforced everywhere per Part 4 security hardening.

## ID-05: Health Contract Compatibility Across Backend & BFF/UI
- **Decision**: Keep `GET /health/ready` returning HTTP 200 `{status: "ready", components: {db, redis}}` (and HTTP 503 when unavailable) while updating `web/src/types/api/contracts.ts` (`HealthReadySchema`) to validate `components` directly (with optional `checks` alias compatibility) and expose runtime mode flags safely without leaking secrets.

## ID-06: Honest Verification Classification Under Offline Docker Constraint
- **Decision**: Never mock or fake live Postgres RLS test passes. Report unit/property/contract/in-process-E2E/Playwright results with exact counts, and mark live Postgres/Redis integration checks (`poe test-int`) `NOT_RUN_ENV (DOCKER_OFFLINE)` whenever Docker Desktop is stopped, providing exact operator verification commands in `DEPLOYMENT_GUIDE.md`.
