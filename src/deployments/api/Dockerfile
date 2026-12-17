# The API image: serves the collected bars and run records over HTTP (`api-service`).
# It reads the same data folder as the collector and reuses the collector's package.
#
# Build it from the REPOSITORY ROOT, because the lock file lives there:
#   docker buildx build --platform linux/amd64 -f src/deployments/api/Dockerfile .
# (release.sh does this for you.)

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    DATA_ROOT=/data \
    API_PORT=4200

WORKDIR /app

# Layer 1: third-party dependencies. Rebuilt only when a pyproject.toml or uv.lock change.
COPY pyproject.toml uv.lock ./
COPY src/deployments/collector/pyproject.toml src/deployments/collector/pyproject.toml
COPY src/deployments/api/pyproject.toml src/deployments/api/pyproject.toml
RUN uv sync --frozen --no-dev --package api --no-install-workspace

# Layer 2: our own code (the collector's package and the API's).
COPY src/deployments/collector/collector_marketdata src/deployments/collector/collector_marketdata
COPY src/deployments/api/api_data src/deployments/api/api_data
COPY src/config src/config
RUN uv sync --frozen --no-dev --package api

# A non-root user. docker compose may override it with the NAS owner of the data folder.
RUN useradd --uid 1000 --create-home api && mkdir /data && chown api /data
USER api
VOLUME /data
EXPOSE 4200

ENTRYPOINT ["api-service"]
