# The dashboard image: the web page over the data API (`dashboard-service`).
# It has no access to the data files: it asks the API container (API_URL), so it needs no volume and no
# part of the collector.
#
# Build it from the REPOSITORY ROOT, because the lock file lives there:
#   docker buildx build --platform linux/amd64 -f src/deployments/dashboard/Dockerfile .
# (release.sh does this for you.)

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    API_URL=http://api:4200 \
    DASHBOARD_PORT=4210

WORKDIR /app

# Layer 1: third-party dependencies. Rebuilt only when a pyproject.toml or uv.lock change.
# uv needs every workspace member's pyproject.toml to read the lock file, even those it does not install.
COPY pyproject.toml uv.lock ./
COPY src/deployments/collector/pyproject.toml src/deployments/collector/pyproject.toml
COPY src/deployments/api/pyproject.toml src/deployments/api/pyproject.toml
COPY src/deployments/dashboard/pyproject.toml src/deployments/dashboard/pyproject.toml
RUN uv sync --frozen --no-dev --package dashboard --no-install-workspace

# Layer 2: our own code, with its templates and static files.
COPY src/deployments/dashboard/dashboard_view src/deployments/dashboard/dashboard_view
RUN uv sync --frozen --no-dev --package dashboard

RUN useradd --uid 1000 --create-home dashboard
USER dashboard
EXPOSE 4210

ENTRYPOINT ["dashboard-service"]
