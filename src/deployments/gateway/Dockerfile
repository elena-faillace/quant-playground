# The IB Gateway image: IB Gateway + IBC (which types the login for us) + a virtual screen.
#
# IB Gateway is a desktop app, so it needs a screen (Xvfb) even though nobody looks at it.
# IBKR only publishes a 64-bit Intel installer, so build with --platform linux/amd64
# (release.sh does). Written by us on purpose; `gnzsnz/ib-gateway-docker` is a good reference
# for IBC settings if something here needs debugging.
#
# Build it from the REPOSITORY ROOT (the COPY paths below start at src/deployments):
#   docker buildx build --platform linux/amd64 -f src/deployments/gateway/Dockerfile .

FROM debian:bookworm-slim

# IBC: https://github.com/IbcAlpha/IBC/releases  (bump together with a re-test of the login)
ARG IBC_VERSION=3.24.2
ARG GATEWAY_INSTALLER_URL=https://download2.interactivebrokers.com/installers/ibgateway/stable-standalone
# "stable" is a moving target: this build installs whatever is stable today and records it in the image.

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl unzip gettext-base tzdata \
        xvfb x11vnc socat procps \
        libxrender1 libxtst6 libxi6 libxext6 libx11-6 libfreetype6 fontconfig \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --uid 1000 --create-home ibkr
WORKDIR /opt

# IBC
RUN curl -fsSL -o ibc.zip "https://github.com/IbcAlpha/IBC/releases/download/${IBC_VERSION}/IBCLinux-${IBC_VERSION}.zip" \
    && unzip -q ibc.zip -d /opt/ibc && rm ibc.zip \
    && chmod +x /opt/ibc/*.sh /opt/ibc/scripts/*.sh

# IB Gateway. IBC wants it in <TWS_PATH>/ibgateway/<major version, e.g. 1050>/ . The version is
# looked up from IBKR's own version file, e.g. "10.50.1j" -> 1050.
RUN full_version=$(curl -fsSL "${GATEWAY_INSTALLER_URL}/version.json" | sed -E 's/.*"buildVersion":"([^"]+)".*/\1/') \
    && major_version=$(echo "$full_version" | awk -F. '{print $1 $2}') \
    && echo "Installing IB Gateway ${full_version} as ${major_version}" \
    && curl -fsSL -o installer.sh "${GATEWAY_INSTALLER_URL}/ibgateway-stable-standalone-linux-x64.sh" \
    && chmod +x installer.sh \
    && ./installer.sh -q -dir "/opt/Jts/ibgateway/${major_version}" \
    && rm installer.sh \
    && echo "${major_version}" > /opt/gateway-major-version \
    && echo "${full_version}" > /opt/gateway-full-version

COPY src/deployments/gateway/ibc-config.ini.template /opt/ibc-config.ini.template
COPY src/deployments/gateway/entrypoint.sh /opt/entrypoint.sh
# /tmp/.X11-unix is where the virtual screen puts its socket; it must exist with these permissions
# or Xvfb prints a harmless but alarming error at every start.
RUN chmod +x /opt/entrypoint.sh && mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix && mkdir -p /home/ibkr/tws-settings && chown -R ibkr /home/ibkr /opt/Jts

USER ibkr
# Where the Gateway keeps its own settings (jts.ini); mount a volume here to keep them across restarts.
VOLUME /home/ibkr/tws-settings

# 4004 is the relay the collector connects to; the Gateway itself listens on 4002 inside the container.
EXPOSE 4004
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD bash -c 'exec 3<>/dev/tcp/127.0.0.1/4002'

ENTRYPOINT ["/opt/entrypoint.sh"]
