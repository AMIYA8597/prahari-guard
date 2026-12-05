# PRAHARI

[![CI](https://github.com/AMIYA8597/prahari-Guard/actions/workflows/ci.yml/badge.svg)](#)

Prahari is a two-sided real-time payment trust layer for banks and a simulated banking consortium. It intercepts authorised-push-payment (APP) scams before the debit, scores downstream mule accounts from money-flow behaviour, executes RBI's draft temporary-debit-hold SOP end to end with human-in-the-loop approvals, traces golden-hour money trails across consortium banks, and provides an auditable evidence-bundle backend for AI-assisted investigations.

## Documentation

- [Project Brief](docs/PROJECT_BRIEF.md)
- [System Design](docs/system-design.md)
- [Data Model & RLS](docs/data-model.md)
- [Domain Rules & State Machines](docs/domain-rules.md)
- [SOP Interpretation Register](docs/sop-interpretation.md)
- [Algorithms](docs/algorithms.md)
- [API Specification](docs/api.md) · [OpenAPI JSON](docs/openapi.json)
- [Security Baseline](docs/security-baseline.md) · [Threat Model](docs/security/threat-model.md)
- [Testing Strategy](docs/testing.md) · [Local Benchmark Results](docs/perf/benchmark-results.md)
- [Runbooks](docs/runbooks/)
- [Project Status](PROJECT_STATUS.md) · [Implementation Plan](IMPLEMENTATION_PLAN.md)
- [Decisions Log](DECISIONS_LOG.md) · [Known Limitations](KNOWN_LIMITATIONS.md)
- [Progress Log](docs/progress.md)
- [Interview Notes](docs/interview-notes.md)
- [Architecture Decision Records](docs/adr/)

## Quickstart (Windows 11 PowerShell)

1. **Prerequisites:** Python 3.12 (`uv python install 3.12`), [uv](https://docs.astral.sh/uv/), Git, Docker Desktop (WSL 2 engine), Supabase CLI.
2. **Install backend dependencies:**
   ```powershell
   uv --directory backend sync
   ```
3. **Create `.env` from template & generate synthetic local keys:**
   ```powershell
   Copy-Item backend\.env.example backend\.env
   uv --directory backend run python scripts/gen_keys.py
   ```
4. **Start local Redis + Supabase Postgres (requires Docker Desktop):**
   ```powershell
   docker compose up -d redis
   uv --directory backend run poe db-start
   uv --directory backend run poe db-reset
   ```
5. **Run API server & checks:**
   ```powershell
   uv --directory backend run poe check      # fmt-check, ruff lint, mypy --strict, unit+property+API tests
   uv --directory backend run poe cov        # enforce >= 85% overall, >= 90% domain coverage
   uv --directory backend run poe sec        # bandit + pip-audit
   uv --directory backend run poe test-e2e   # 3-bank digital arrest, mule ring, kirana false-positive guard
   uv --directory backend run poe perf       # scoring p95 latency benchmark (< 30 ms local)
   uv --directory backend run poe dev        # Uvicorn on http://127.0.0.1:8000
   ```
6. **Run deterministic demo scenarios via CLI:**
   ```powershell
   uv --directory backend run prahari scenario run digital_arrest
   uv --directory backend run prahari scenario run mule_ring
   uv --directory backend run prahari scenario run kirana_fp_guard
   ```

## License

Planned: **MIT** (to be added in a dedicated commit).
