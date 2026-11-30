#!/bin/sh
set -e

# A committed/restarted image can carry a stale X lock, which makes Xvfb exit
# and leaves the app without a display.
rm -f /tmp/.X99-lock /tmp/.X11-unix/X99
Xvfb :99 -screen 0 1600x1000x24 -nolisten tcp >/tmp/xvfb.log 2>&1 &
for _ in $(seq 1 40); do [ -S /tmp/.X11-unix/X99 ] && break; sleep 0.25; done

x11vnc -storepasswd "${VNC_PASSWORD:-sone}" /tmp/vncpass >/dev/null 2>&1
x11vnc -display :99 -forever -shared -rfbauth /tmp/vncpass -rfbport 5900 >/tmp/x11vnc.log 2>&1 &

# Sone binds MCP to 127.0.0.1:5577; forward the published port to it instead of
# binding 5577 ourselves (which would make Sone's bind fail with EADDRINUSE).
socat TCP-LISTEN:5578,fork,reuseaddr TCP:127.0.0.1:5577 >/tmp/socat.log 2>&1 &

exec dbus-run-session -- sone
