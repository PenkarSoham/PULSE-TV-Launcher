#!/bin/sh
# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
# Install PULSE for the current user on Raspberry Pi OS (desktop).
#   ./install.sh            full install
#   ./install.sh --no-apt   skip system packages
set -eu

DIR=$(cd "$(dirname "$0")" && pwd)
ME=$(id -un)
[ "$(id -u)" -ne 0 ] || { echo "Run as your normal user, not root. The script asks for sudo when needed." >&2; exit 1; }
case "$ME" in *[!a-z0-9_-]*) echo "Unsupported user name: $ME" >&2; exit 1 ;; esac

APT=1
for arg in "$@"; do
  case "$arg" in
    --no-apt) APT=0 ;;
    *) echo "usage: $0 [--no-apt]" >&2; exit 2 ;;
  esac
done

say() { printf '\n== %s\n' "$1"; }

if [ "$APT" -eq 1 ]; then
  say "Installing system packages"
  sudo apt-get update
  sudo apt-get install -y cec-utils v4l-utils chromium mpg123 espeak-ng alsa-utils pulseaudio-utils ffmpeg \
    python3-venv python3-tk x11-xserver-utils xinput network-manager git \
    fonts-noto-core fonts-noto-cjk fonts-noto-color-emoji
  # DRM module for Prime Video and Netflix (Raspberry Pi OS repository only).
  sudo apt-get install -y libwidevinecdm0 || echo "Widevine not available; protected video may not play."
fi

say "Python environment"
[ -x "$DIR/.venv/bin/python" ] || python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/python" -m pip install -q --upgrade pip
"$DIR/.venv/bin/python" -m pip install -q -r "$DIR/requirements.txt"

say "Root helper for shutdown, updates and repair"
sudo install -o root -g root -m 755 "$DIR/system/pulse-helper" /usr/local/sbin/pulse-helper
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
printf '%s ALL=(root) NOPASSWD: /usr/local/sbin/pulse-helper\n' "$ME" > "$tmp"
sudo visudo -cqf "$tmp"
sudo install -o root -g root -m 440 "$tmp" /etc/sudoers.d/pulse

say "Permissions"
sudo usermod -aG video,input,audio,netdev,bluetooth "$ME"

say "Start on login"
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/pulse.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=PULSE TV Launcher
Comment=Start PULSE on login
Exec="$DIR/run.sh"
X-GNOME-Autostart-enabled=true
EOF
chmod +x "$DIR/run.sh"

[ -f "$DIR/.env" ] || { cp "$DIR/.env.example" "$DIR/.env"; chmod 600 "$DIR/.env"; }

say "Done"
echo "Make sure the desktop logs in automatically (sudo raspi-config > System > Boot / Auto Login),"
echo "then reboot. To start now without rebooting:  $DIR/run.sh"
