# Sone is a Linux-only Tauri app (WebKitGTK/GTK/ALSA) and its MCP server only
# runs inside the GUI process, so on macOS we run the prebuilt amd64 .deb under
# Docker + Xvfb. The MCP server binds 127.0.0.1:5577 inside the container, which
# a published port cannot reach, so entrypoint.sh republishes it on 5578.
FROM debian:bookworm

ARG SONE_VERSION=0.23.0

ENV DEBIAN_FRONTEND=noninteractive \
    DISPLAY=:99 \
    WEBKIT_DISABLE_COMPOSITING_MODE=1 \
    WEBKIT_DISABLE_DMABUF_RENDERER=1 \
    LIBGL_ALWAYS_SOFTWARE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl dbus dbus-x11 \
        libwebkit2gtk-4.1-0 libgtk-3-0 libayatana-appindicator3-1 \
        libgstreamer1.0-0 gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
        gstreamer1.0-plugins-bad gstreamer1.0-libav gstreamer1.0-alsa \
        libsecret-1-0 libasound2 librsvg2-common \
        xvfb x11vnc xdotool imagemagick socat procps \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL -o /tmp/sone.deb \
        "https://github.com/lullabyX/sone/releases/download/v${SONE_VERSION}/SONE_${SONE_VERSION}_amd64.deb" \
    && apt-get update && apt-get install -y --no-install-recommends /tmp/sone.deb \
    && rm -f /tmp/sone.deb && rm -rf /var/lib/apt/lists/*

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 5900 5578
ENTRYPOINT ["/entrypoint.sh"]
