# syntax=docker/dockerfile:1
# Build context: project root (../../ relative to docker-compose.yml)

# ── builder: install deps into /install ──────────────────────────────────────
FROM python:3.12-slim AS builder

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY services/guest-service/requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# ── production image ──────────────────────────────────────────────────────────
FROM python:3.12-slim AS prod

RUN groupadd -r appgroup && useradd -r -g appgroup -u 1000 appuser

WORKDIR /app

COPY --from=builder /install /usr/local

# Copy shared libs then service code
COPY --chown=appuser:appgroup shared/ ./shared/
COPY --chown=appuser:appgroup services/guest-service/ .

USER 1000:1000

EXPOSE 8004

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://localhost:8004/health/live')"

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8004", "--workers", "4"]
