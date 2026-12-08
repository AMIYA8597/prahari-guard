# PRAHARI Development Guide

Engineering rules in [`AGENTS.md`](AGENTS.md) govern all changes across the repository:

1. **Workspace Layout**:
   - `backend/`: Python 3.12 + `uv` + `poethepoet` (`domain/`, `ports/`, `application/`, `adapters/`, `api/`, `workers/`, `cli/`). `domain/` must stay pure Python with zero FastAPI/SQLAlchemy I/O imports.
   - `ai/`: Python 3.12 + `uv` (`inference/`, `investigator/`, `rag/`, `features/`, `training/`, `artifacts/`).
   - `web/`: Next.js 15 App Router (`app/`, `components/`, `lib/`, `types/`, `tests/`, `e2e/`).
   - `supabase/migrations/`: Authoritative SQL migrations (`16` ordered files). Never modify applied migrations; keep `backend/src/prahari/adapters/db/tables.py` synced.
2. **Code Quality Commands**:
   - Backend: `Set-Location backend; uv run poe fmt; uv run poe check` (runs `ruff`, `mypy --strict src`, and `pytest`).
   - API Schema Regeneration: Re-export `docs/openapi.json` whenever backend Pydantic schemas/routes change, then run `Set-Location web; npm run gen:api`.
   - Frontend: `Set-Location web; npm run check; npm run build`.
   - AI: `Set-Location ai; uv run ruff check .; uv run pytest`.
3. **Commit & Secrets Hygiene**: Never commit `.env` files, real customer data, real bank IFSC codes, or `pickle` artifacts.
