#!/usr/bin/env bash
# Starts everything the Gateway needs, then hands over to IBC, which logs in and keeps it running.
#
#   Xvfb   a virtual screen, because IB Gateway is a desktop app
#   x11vnc optional: lets you see the screen, for the (rare) manual login. Only if VNC_PASSWORD is set.
#   socat  relays 0.0.0.0:4004 -> 127.0.0.1:4002. The Gateway accepts API connections only from
#          inside its own container, so this is how the collector container reaches it.
#   IBC    types the credentials, dismisses dialogs, restarts the Gateway daily.
set -euo pipefail

: "${IB_USERID:?Set IB_USERID (the paper login) in docker-compose.yml}"
: "${IB_PASSWORD:?Set IB_PASSWORD in docker-compose.yml}"
export AUTO_RESTART_TIME="${AUTO_RESTART_TIME:-04:00 AM}"
JAVA_HEAP_MB="${JAVA_HEAP_MB:-768}"

GATEWAY_MAJOR_VERSION=$(cat /opt/gateway-major-version)
GATEWAY_PATH="/opt/Jts/ibgateway/${GATEWAY_MAJOR_VERSION}"
IBC_CONFIG=/home/ibkr/ibc-config.ini
echo "IB Gateway $(cat /opt/gateway-full-version), heap ${JAVA_HEAP_MB} MB"

# Settings file with the credentials in it: readable by this user only.
umask 077
envsubst < /opt/ibc-config.ini.template > "${IBC_CONFIG}"
umask 022

# Cap the Java heap: drop any existing -Xmx line, then add ours.
VMOPTIONS="${GATEWAY_PATH}/ibgateway.vmoptions"
sed -i '/^-Xmx/d' "${VMOPTIONS}"
echo "-Xmx${JAVA_HEAP_MB}m" >> "${VMOPTIONS}"

export DISPLAY=:1
Xvfb "${DISPLAY}" -ac -screen 0 1024x768x24 &
sleep 2

if [ -n "${VNC_PASSWORD:-}" ]; then
    x11vnc -display "${DISPLAY}" -forever -shared -passwd "${VNC_PASSWORD}" -rfbport 5900 -bg -quiet
fi

socat TCP-LISTEN:4004,fork,reuseaddr TCP:127.0.0.1:4002 &

exec /opt/ibc/scripts/ibcstart.sh "${GATEWAY_MAJOR_VERSION}" --gateway \
    --tws-path=/opt/Jts \
    --tws-settings-path=/home/ibkr/tws-settings \
    --ibc-path=/opt/ibc \
    --ibc-ini="${IBC_CONFIG}" \
    --mode=paper
