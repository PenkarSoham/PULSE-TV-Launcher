#!/bin/sh
# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
# Remove PULSE's system integration. Add --purge to delete settings and paired phones too.
set -eu
rm -f "$HOME/.config/autostart/pulse.desktop"
sudo rm -f /etc/sudoers.d/pulse /usr/local/sbin/pulse-helper
if [ "${1:-}" = "--purge" ]; then rm -rf "$HOME/.local/share/pulse"; fi
echo "PULSE removed from startup. The program folder was left in place."
