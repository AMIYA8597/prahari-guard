# PRAHARI API Documentation

- **Machine-Readable OpenAPI Specification**: [`docs/openapi.json`](docs/openapi.json) (`89` paths, `99` HTTP operations, `177` component schemas).
- **Generated TypeScript Client Types**: [`web/src/types/api/openapi.d.ts`](web/src/types/api/openapi.d.ts) and [`web/src/types/api/contracts.ts`](web/src/types/api/contracts.ts).
- **Full Endpoint Reconciliation Inventory**: [API_CONTRACT_INVENTORY.md](API_CONTRACT_INVENTORY.md).

## Authentication & Error Conventions

- **Human UI Sessions**: Supabase Auth JWTs verified via JWKS/HS256 (`web/` uses `/api/auth/session` `httpOnly` cookies + `/api/proxy/[...path]` BFF with CSRF checks).
- **Machine API Clients (`/v1/payments/score`, ingest)**: API Key + HMAC-SHA256 request signing + timestamp & nonce replay checks (`SignedClient`).
- **Errors**: All API errors serialize as RFC 9457 `application/problem+json` (`urn:prahari:problem:<code>`), returning `404` for cross-tenant lookups.
- **Metrics**: `GET /metrics` requires `Authorization: Bearer <METRICS_TOKEN>`.
