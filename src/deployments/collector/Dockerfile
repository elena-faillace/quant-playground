# The collector image: a service that runs a collection pass on a schedule (`collector-service`),
# and starts one when asked over HTTP on port 4220.
# `collect-bars` is installed too, for a one-off pass from the container's terminal.
#
# Build it from the REPOSITORY ROOT, because the lock file lives there:
#   docker buildx build --platform linux/amd64 -f src/deployments/collector/Dockerfile .
# (release.sh does this for you.)

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    DATA_ROOT=/data

WORKDIR /app

# Layer 1: third-party dependencies. Rebuilt only when pyproject.toml or uv.lock change.
# Only the collector's own dependencies are installed (not the notebooks' pandas, alpaca, jupyter).
COPY pyproject.toml uv.lock ./
COPY src/deployments/collector/pyproject.toml src/deployments/collector/pyproject.toml
RUN uv sync --frozen --no-dev --package collector --no-install-workspace

# Layer 2: the collector's own code.
COPY src/deployments/collector/collector_marketdata src/deployments/collector/collector_marketdata
COPY src/config src/config
RUN uv sync --frozen --no-dev --package collector

# A non-root user. docker compose may override it with the NAS owner of the data folder.
RUN useradd --uid 1000 --create-home collector && mkdir /data && chown collector /data
USER collector
VOLUME /data
EXPOSE 4220

ENTRYPOINT ["collector-service"]
