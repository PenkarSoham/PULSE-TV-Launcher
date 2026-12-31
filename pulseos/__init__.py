# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""PULSE TV Launcher for Raspberry Pi."""

__version__ = "2.6.1"

# The phone app (remote/) is installed separately, so the TV tells it which version it expects when it connects.
REMOTE_LATEST = "2.6.1"     # newest phone app that matches this PULSE
REMOTE_MIN = "2.3.0"        # older phone apps are told they must update
