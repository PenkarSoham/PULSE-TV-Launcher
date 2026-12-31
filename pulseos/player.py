# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""What is playing on the TV, for the phone remote.

An add-on describes its player with report(); any other web page with a <video> is described from what the
browser says. control() sends a phone's command back to whichever of the two is playing."""
import json
import logging
import math
import threading
import time
from urllib.parse import urlsplit

log = logging.getLogger("pulse.player")

STALE = 15          # seconds without a report before an add-on's player is considered gone
COMMANDS = ("play", "pause", "playpause", "seek", "seek_by", "speed", "audio", "quality", "subtitles")
CHOICES = {"speed": "speeds", "audio": "audios", "quality": "qualities", "subtitles": "subtitle_options"}
PAGE_SPEEDS = (0.5, 0.75, 1, 1.25, 1.5, 2)


def _text(value, limit=200):
    return str(value).strip()[:limit] if isinstance(value, (str, int, float)) else ""


def _number(value, low=0.0, high=10 ** 7, default=0.0):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return min(high, max(low, value)) if math.isfinite(value) else default


def _options(value):
    """Tracks as [{id, label}]; an add-on may give plain strings."""
    found = []
    for item in value if isinstance(value, (list, tuple)) else []:
        ident, label = (item.get("id"), item.get("label")) if isinstance(item, dict) else (item, item)
        ident = _text(ident, 80)
        if ident:
            found.append({"id": ident, "label": _text(label, 80) or ident})
    return found[:40]


def _poster(value, prefix):
    """Only the add-on's own pictures or https ones reach the phone."""
    value = _text(value, 600)
    parts = urlsplit(value)
    if parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost"):
        value, parts = parts.path, urlsplit(parts.path)
    if parts.scheme == "https":
        return value
    return value if not parts.scheme and value.startswith(prefix + "/") and ".." not in value else ""


def clean(info, prefix):
    if not isinstance(info, dict) or not _text(info.get("title")):
        raise ValueError("player info needs at least a title")
    speeds = [s for s in (_number(v, 0, 16) for v in info.get("speeds") or []) if s > 0][:20]
    show = _text(info.get("show"))
    kind = info.get("kind") if info.get("kind") in ("movie", "episode", "video") else ("episode" if show else "video")
    duration = _number(info.get("duration"))
    return {"kind": kind, "title": _text(info.get("title")), "show": show,
            "season": int(_number(info.get("season"), 0, 9999)), "episode": int(_number(info.get("episode"), 0, 99999)),
            "poster": _poster(info.get("poster"), prefix), "duration": duration,
            "position": _number(info.get("position"), 0, duration or 10 ** 7), "playing": bool(info.get("playing")),
            "speed": _number(info.get("speed"), 0.0625, 16, 1.0), "speeds": speeds,
            "audio": _text(info.get("audio"), 80), "audios": _options(info.get("audios")),
            "quality": _text(info.get("quality"), 80), "qualities": _options(info.get("qualities")),
            "subtitles": _text(info.get("subtitles"), 80), "subtitle_options": _options(info.get("subtitle_options"))}


class Player:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = None            # (addon_id, cleaned info, time received)
        self.hooks = {}              # addon_id -> (mount prefix, control function or None)
        self.page = lambda: None     # the generic <video> on screen, set by services

    def register(self, addon_id, prefix, control=None):
        self.hooks[addon_id] = (prefix, control if callable(control) else None)

    def report(self, addon_id, info):
        prefix = self.hooks.get(addon_id, (f"/addon/{addon_id}", None))[0]
        info = clean(info, prefix)
        with self.lock:
            self.state = (addon_id, info, time.monotonic())

    def clear(self, addon_id=None):
        with self.lock:
            if self.state and addon_id in (None, self.state[0]):
                self.state = None

    def current(self):
        with self.lock:
            state = self.state
        if state and time.monotonic() - state[2] <= STALE:
            addon_id, info, at = state
            out = {**info, "source": addon_id}
            if out["playing"]:
                out["position"] += (time.monotonic() - at) * out["speed"]
                if out["duration"]:
                    out["position"] = min(out["position"], out["duration"])
            return out
        page = self.page()
        if not page:
            return None
        return {**clean(page, "/none"), "source": "", "speeds": list(PAGE_SPEEDS)}

    def control(self, command, value=None, browser=None):
        """True when the player took the command."""
        now = self.current()
        if not now or command not in COMMANDS:
            return False
        if command in ("seek", "seek_by"):
            value = _number(value, -10 ** 7, default=None)
            if value is None:
                return False
        elif command == "speed":
            value = _number(value, default=0)
            if value not in now["speeds"]:
                return False
        elif command in CHOICES:
            value = _text(value, 80)
            if value not in [o["id"] for o in now[CHOICES[command]]]:
                return False
        else:
            value = None
        if browser is None:
            from .browser import browser
        source = now["source"]
        if not source:
            if command in ("audio", "quality", "subtitles"):
                return False
            return browser.media("seek_to" if command == "seek" else command, value or 0)
        prefix, hook = self.hooks.get(source, (f"/addon/{source}", None))
        try:
            if hook:
                return bool(hook(command, value))
            # No Python hook: ask the add-on's own page, and only while that page is the one on screen.
            return bool(browser.cdp.evaluate(
                "location.pathname.startsWith(%s) && typeof window.pulsePlayerControl === 'function' "
                "&& window.pulsePlayerControl(%s, %s) !== false" % tuple(map(json.dumps, (prefix + "/", command, value))),
                gesture=True))
        except Exception:
            log.exception("control %s from %s", command, source)
            return False


player = Player()
