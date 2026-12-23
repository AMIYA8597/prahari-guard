# Multi-stage production container for PRAHARI Layer 1 Backend (non-root, single-worker)
FROM python:3.12-slim AS builder

WORKDIR /build
ENV UV_PROJECT_ENVIRONMENT=/app/.venv
RUN pip install --no-cache-dir "uv>=0.6,<1"

COPY pyproject.toml uv.lock README.md* ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY config ./config
ARG INSTALL_ONNX=false
RUN if [ "$INSTALL_ONNX" = "true" ]; then uv sync --frozen --no-dev --no-editable --extra onnx; else uv sync --frozen --no-dev --no-editable; fi


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PRAHARI_CONFIG_DIR=/app/config

RUN groupadd --system prahari && useradd --system --gid prahari --home /app --shell /usr/sbin/nologin prahari

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /build/config /app/config

RUN mkdir -p /app/var/evidence_store/quarantine /app/var/evidence_store/approved && \
    chown -R root:prahari /app && \
    chmod -R a-w /app/config /app/.venv && \
    chown -R prahari:prahari /app/var && \
    chmod 0750 /app/var /app/var/evidence_store /app/var/evidence_store/quarantine /app/var/evidence_store/approved

USER prahari

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; resp = urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3); sys.exit(0 if resp.status == 200 else 1)"]

CMD ["uvicorn", "prahari.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--no-access-log"]
