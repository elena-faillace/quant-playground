#!/usr/bin/env bash
# Starts everything the Gateway needs, then hands over to IBC, which logs in and keeps it running.
#
#   Xvfb   a virtual screen, because IB Gateway is a desktop app
#   x11vnc optional: lets you see the screen, for the (rare) manual login. Only if VNC_PASSWORD is set.
#   socat  relays 0.0.0.0:4004 -> 127.0.0.1:4002. The Gateway accepts API connections only from
#          inside its own container, so this is how the collector container reaches it.
#   IBC    types the credentials, dismisses dialogs, restarts the Gateway daily.
set -euo pipefail

# Our own messages start with ">>>" and a UTC time, so they stand out from IBC's and the Gateway's
# output. That output is left unfiltered on purpose: it is what you need when a login goes wrong.
log() {
    echo ">>> $(date -u '+%Y-%m-%d %H:%M:%S') | $*"
}

: "${IB_USERID:?Set IB_USERID (the paper login) in docker-compose.yml}"
: "${IB_PASSWORD:?Set IB_PASSWORD in docker-compose.yml}"
export AUTO_RESTART_TIME="${AUTO_RESTART_TIME:-04:00 AM}"
JAVA_HEAP_MB="${JAVA_HEAP_MB:-768}"

GATEWAY_MAJOR_VERSION=$(cat /opt/gateway-major-version)
GATEWAY_PATH="/opt/Jts/ibgateway/${GATEWAY_MAJOR_VERSION}"
IBC_CONFIG=/home/ibkr/ibc-config.ini
log "Starting IB Gateway $(cat /opt/gateway-full-version) (paper login, heap ${JAVA_HEAP_MB} MB, auto-restart ${AUTO_RESTART_TIME})"

# Settings file with the credentials in it: readable by this user only.
umask 077
envsubst < /opt/ibc-config.ini.template > "${IBC_CONFIG}"
umask 022

# Cap the Java heap: drop any existing -Xmx line, then add ours.
VMOPTIONS="${GATEWAY_PATH}/ibgateway.vmoptions"
sed -i '/^-Xmx/d' "${VMOPTIONS}"
echo "-Xmx${JAVA_HEAP_MB}m" >> "${VMOPTIONS}"

export DISPLAY=:1
# A container that is restarted (not recreated) keeps its files, including the lock the previous
# virtual screen left behind, and Xvfb then refuses to start: "Server is already active for display 1".
rm -f /tmp/.X1-lock /tmp/.X11-unix/X1
Xvfb "${DISPLAY}" -ac -screen 0 1024x768x24 &
XVFB_PID=$!

# Wait until the screen exists, instead of hoping that two seconds are enough.
for _ in $(seq 1 20); do
    [ -S /tmp/.X11-unix/X1 ] && break
    kill -0 "${XVFB_PID}" 2> /dev/null || { log "Xvfb did not start" >&2; exit 1; }
    sleep 0.5
done

if [ -n "${VNC_PASSWORD:-}" ]; then
    x11vnc -display "${DISPLAY}" -forever -shared -passwd "${VNC_PASSWORD}" -rfbport 5900 -bg -quiet
fi

socat TCP-LISTEN:4004,fork,reuseaddr TCP:127.0.0.1:4002 &
log "Virtual screen and port relay (4004 -> 4002) started"

# The Gateway opens its API port only once it is logged in (the healthcheck relies on this too),
# so a change of that port is the plainest statement of what the Gateway is doing.
watch_api_port() {
    local was=closed now
    while sleep 10; do
        if (exec 3<>/dev/tcp/127.0.0.1/4002) 2> /dev/null; then now=open; else now=closed; fi
        if [ "${now}" = open ] && [ "${was}" = closed ]; then
            log "Gateway API port 4002 is open: logged in and ready"
        elif [ "${now}" = closed ] && [ "${was}" = open ]; then
            log "Gateway API port 4002 is closed: logged out or restarting"
        fi
        was=${now}
    done
}
watch_api_port &

exec /opt/ibc/scripts/ibcstart.sh "${GATEWAY_MAJOR_VERSION}" --gateway \
    --tws-path=/opt/Jts \
    --tws-settings-path=/home/ibkr/tws-settings \
    --ibc-path=/opt/ibc \
    --ibc-ini="${IBC_CONFIG}" \
    --mode=paper
