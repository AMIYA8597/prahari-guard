# syntax=docker/dockerfile:1
# Opt-in PRAHARI backend image that also ships the Layer 2 `ai` package, so the ONNX payer
# model bridge and the LangGraph investigator actually run in the container (the default
# backend/Dockerfile stays lean for the free tier and always uses the YAML/deterministic
# fallbacks). Build from the REPO ROOT (the context must contain backend/ and ai/):
#
#   docker build -f docker/backend-ai.Dockerfile -t prahari-backend:ai .
#
# Model binaries are not tracked in git. Mount them at /app/ai/artifacts/models (and
# calibrators) or bake them in a downstream image; every artifact is sha256-verified against
# its manifest at load time, and ENV=prod with PAYER_MODEL_PROVIDER=onnx refuses to start
# unless the manifest is APPROVED and the checksums match.

FROM python:3.12-slim AS builder

WORKDIR /build
ENV UV_PROJECT_ENVIRONMENT=/app/.venv
RUN pip install --no-cache-dir "uv>=0.6,<1"

# Backend from its own lockfile (same as backend/Dockerfile).
COPY backend/pyproject.toml backend/uv.lock ./backend/
RUN cd backend && uv sync --frozen --no-dev --no-install-project
COPY backend/src ./backend/src
COPY backend/config ./backend/config
COPY backend/README.md* ./backend/
RUN cd backend && uv sync --frozen --no-dev --no-editable

# AI runtime dependencies from ai/uv.lock: base deps only (no torch/training extras), hash
# pinned, minus the backend itself (installed above from backend/uv.lock).
COPY ai/pyproject.toml ai/uv.lock ./ai/
RUN cd ai && uv export --frozen --no-dev --no-emit-project --no-emit-package prahari \
        -o /tmp/ai-requirements.txt \
    && uv pip install --python /app/.venv/bin/python --no-deps -r /tmp/ai-requirements.txt


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PRAHARI_CONFIG_DIR=/app/config \
    PYTHONPATH=/app

# LightGBM/XGBoost wheels link against the GNU OpenMP runtime.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system prahari && useradd --system --gid prahari --home /app --shell /usr/sbin/nologin prahari

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /build/backend/config /app/config
# `ai` source (importable via PYTHONPATH=/app; AI_ROOT=/app/ai, REPO_ROOT=/app) and the SOP
# interpretation doc the policy RAG corpus indexes. See backend-ai.Dockerfile.dockerignore.
COPY ai /app/ai
COPY docs/sop-interpretation.md /app/docs/sop-interpretation.md

RUN mkdir -p /app/var/evidence_store/quarantine /app/var/evidence_store/approved && \
    chown -R root:prahari /app && \
    chmod -R a-w /app/config /app/.venv /app/ai /app/docs && \
    chown -R prahari:prahari /app/var && \
    chmod 0750 /app/var /app/var/evidence_store /app/var/evidence_store/quarantine /app/var/evidence_store/approved

USER prahari

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; resp = urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3); sys.exit(0 if resp.status == 200 else 1)"]

CMD ["uvicorn", "prahari.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--no-access-log"]
