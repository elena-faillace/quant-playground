#!/usr/bin/env bash
# Start the IB Gateway on this laptop, in a container, so `collect-bars` and the notebooks
# have something to connect to. It replaces the TWS desktop app.
#
#   ./src/quant_playground/start-local-gateway.sh             start it and wait until it is logged in
#   ./src/quant_playground/start-local-gateway.sh --collect   ...and then run one `collect-bars` pass against it
#   docker stop quant-gateway-local                           stop it (the container removes itself)
#
# The paper login (IB_USERID, IB_PASSWORD) is read from src/quant_playground/.env.
#
# IMPORTANT: a paper login can be active in only one place. Starting this logs in with the same
# user as the Gateway on the NAS, which knocks the NAS one offline. Stop the NAS Gateway first,
# and start it again after you stop this one.
set -euo pipefail

IMAGE="${GATEWAY_IMAGE:-quant-gateway-amd64:v0.3.0}"
NAME=quant-gateway-local
PORT=4004
MAX_WAIT_SECONDS=300

cd "$(git rev-parse --show-toplevel)"

if ! docker image inspect "${IMAGE}" > /dev/null 2>&1; then
    echo "Image ${IMAGE} not found: building it (the Gateway is x86-only, so this is slow on a Mac)."
    docker buildx build --platform linux/amd64 -f src/deployments/gateway/Dockerfile -t "${IMAGE}" --load .
fi

ENV_FILE=src/quant_playground/.env

# The value of KEY in the .env file (read as plain text, so unusual characters in a password are safe).
env_value() {
    grep -E "^$1=" "${ENV_FILE}" 2> /dev/null | tail -n 1 | cut -d= -f2-
}

# The login comes from the shell if already set, then the .env file, otherwise it is asked for (not echoed).
IB_USERID="${IB_USERID:-$(env_value IB_USERID)}"
IB_PASSWORD="${IB_PASSWORD:-$(env_value IB_PASSWORD)}"
if [ -z "${IB_USERID}" ]; then read -r -p "IBKR paper user name: " IB_USERID; fi
if [ -z "${IB_PASSWORD}" ]; then read -r -s -p "IBKR paper password: " IB_PASSWORD; echo; fi
export IB_USERID IB_PASSWORD

gateway_status() {
    docker inspect --format '{{.State.Health.Status}}' "${NAME}" 2> /dev/null || true
}

if [ "$(gateway_status)" = "healthy" ]; then
    echo "${NAME} is already running and logged in: reusing it."
else
    docker rm -f "${NAME}" > /dev/null 2>&1 || true
    docker run -d --rm --name "${NAME}" \
        -e IB_USERID -e IB_PASSWORD -e TZ=UTC \
        -p "127.0.0.1:${PORT}:4004" \
        "${IMAGE}" > /dev/null

    echo "Started ${NAME}. Waiting for the login (usually 1-2 minutes)..."
    waited=0
    until [ "$(gateway_status)" = "healthy" ]; do
        if [ "${waited}" -ge "${MAX_WAIT_SECONDS}" ]; then
            echo "Not logged in after ${MAX_WAIT_SECONDS}s. See: docker logs ${NAME}" >&2
            exit 1
        fi
        sleep 5
        waited=$((waited + 5))
    done

fi

echo "Logged in. Stop it with: docker stop ${NAME}"

# Point the collector at this Gateway instead of the TWS port in .env.
export IBKR_HOST=127.0.0.1 IBKR_PAPER_PORT="${PORT}"
if [ "${1:-}" = "--collect" ]; then
    uv run collect-bars
else
    echo "To collect: ./src/quant_playground/start-local-gateway.sh --collect   (or set IBKR_HOST=127.0.0.1 IBKR_PAPER_PORT=${PORT})"
fi
