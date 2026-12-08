# PART 6 — Milestone 1: Container Build Report

- **Date**: 2026-12-06 (IST)
- **Container Runtime Execution Status**: **BLOCKED** (`DOCKER_OFFLINE`: `com.docker.service` stopped, non-elevated session, WSL2 kernel absent)
- **Static Configuration & Image Hygiene Inspection Status**: **PASS (with 3 findings)**

---

## 1. Container Build Matrix

| Image / File | Intended Build Command | Execution Status | Static Audit Findings |
| --- | --- | --- | --- |
| `backend/Dockerfile` | `docker build -t prahari-backend:ci backend` | **BLOCKED** (`DOCKER_OFFLINE`) | Multi-stage `python:3.12-slim` + `uv sync --frozen --no-dev`; creates non-root system user `prahari`; sets `chmod -R a-w /app/src /app/config /app/.venv`; configures `/app/var/evidence_store/{quarantine,approved}` (`0750`); runs Uvicorn with `--no-server-header`; defines `HEALTHCHECK` on `http://127.0.0.1:8000/health/live`. `backend/.dockerignore` excludes `.env`, `.env.*` (except `.env.example`), `.venv/`, `tests/`, caches. **Gap**: `ai/` is outside `backend/` build context, so `PAYER_MODEL_PROVIDER=onnx` requires a volume mount at runtime or `yaml` provider. |
| `web/Dockerfile` | `docker build -t prahari-web:ci web` | **BLOCKED** (`DOCKER_OFFLINE`) | Multi-stage `node:22-alpine` (`deps`, `builder`, `runtime`); runs `npm ci` + `npm run build`; creates non-root `nextjs` (`uid 1001`); copies `package.json`, `package-lock.json`, `node_modules`, `.next`, `public`, `next.config.ts`; defines `HEALTHCHECK` on `http://127.0.0.1:3000/api/auth/session`. **Gap**: `web/.dockerignore` does **not** exist, so `COPY . .` in `builder` would transmit host `node_modules/`, `.next/`, `playwright-report/`, and any local `.env*` files into the build context. |
| `docker-compose.yml` | `docker compose --profile app build` | **BLOCKED** (`DOCKER_OFFLINE`) | `redis` uses `redis:7-alpine`, `read_only: true`, `tmpfs /data`, `cap_drop: [ALL]`, `no-new-privileges:true`. `api` and `web` also drop all capabilities and set `no-new-privileges:true` + memory/CPU limits. **Gap**: `docker-compose.yml` defines no Postgres service and `api` depends on `./backend/.env` where default `127.0.0.1:54322` would fail inside a container unless rewritten to `host.docker.internal` or a remote DSN. Also no dedicated `worker` service is declared. |

---

## 2. Secret & Credential Hygiene Inspection

- Verified no `.env` file exists inside `backend/` or `web/` (only `.env.example` templates).
- Verified `backend/.dockerignore` explicitly excludes `.env` and `.env.*` (except `!.env.example`).
- Recommended pre-container-build hardening: add `web/.dockerignore` excluding `node_modules/`, `.next/`, `.env*`, `!.env.example`, `playwright-report/`, `test-results/` before running `docker build` on a Docker-enabled host.
