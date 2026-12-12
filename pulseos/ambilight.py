# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Run the TV backlight worker according to the settings and keep it running."""
import json
import logging
import os
import re
import subprocess
import sys
import threading
import uuid
from pathlib import Path

from . import core
from .ambilight_worker import DEFAULTS, EXIT_FATAL

log = logging.getLogger("pulse")

CHOICES = {"output": ("pulse_esp", "wled", "ddp", "e131", "udpraw"), "source": ("screen", "capture", "bridge"),
           "start": ("top_left", "top_right", "bottom_right", "bottom_center", "bottom_left"),
           "direction": ("cw", "ccw"), "color_order": ("rgb", "rbg", "grb", "gbr", "brg", "bgr"),
           "smooth": ("off", "low", "medium", "high")}
RANGES = {"port": (0, 65535), "listen_port": (1024, 65535), "leds_top": (0, 600), "leds_right": (0, 400),
          "leds_bottom": (0, 600), "leds_left": (0, 400), "bottom_gap": (0, 200), "depth": (3, 25),
          "brightness": (5, 100), "saturation": (50, 200), "gamma": (10, 30), "fps": (10, 30)}


def clean(current, patch):
    """`current` with every valid value from `patch` applied."""
    out = {**current}
    for key, value in (patch or {}).items():
        default = core.DEFAULT_SETTINGS["ambilight"].get(key)
        if default is None or type(value) is not type(default) and not (type(default) is int and type(value) is float):
            continue
        if key in CHOICES and value not in CHOICES[key]:
            continue
        if key in RANGES:
            value = max(RANGES[key][0], min(RANGES[key][1], int(value)))
        if key == "host":
            value = value.strip()
            if not re.fullmatch(r"[A-Za-z0-9.-]{0,100}", value):
                continue
        if key == "video_device" and not re.fullmatch(r"/dev/video\d{1,3}", value):
            continue
        out[key] = value
    if sum(out[k] for k in ("leds_top", "leds_right", "leds_bottom", "leds_left")) == 0:
        return current
    return out


def capture_devices(sysfs=Path("/sys/class/video4linux")):
    """USB video devices (capture cards); the Pi's own codec and camera-processor nodes are left out."""
    found = []
    for node in sorted(sysfs.glob("video*"), key=lambda p: int(p.name[5:] or 0)):
        try:
            if "usb" not in str((node / "device").resolve()) or (node / "index").read_text().strip() != "0":
                continue
            found.append({"path": f"/dev/{node.name}", "name": (node / "name").read_text().strip()[:60]})
        except OSError:
            continue
    return found


def token():
    return (core.secrets_store.data.get("tv_token") or os.environ.get("ESP_TV_TOKEN", "")).strip()


def tv_id():
    """Made once and kept: the board remembers which TV it last talked to."""
    path = core.DATA / "ambilight-tv-id"
    try:
        value = path.read_text().strip()
        if re.fullmatch(r"[A-Za-z0-9-]{8,64}", value):
            return value
    except OSError:
        pass
    value = str(uuid.uuid4())
    core.write_atomic(path, value)
    return value


class Controller:
    RETRY = 5

    def __init__(self):
        self.lock = threading.RLock()
        self.process = None
        self.timer = None
        self.failures = 0
        self.closed = False
        self.last = {"state": "off", "message": "Off", "fps": 0, "bars": [0, 0, 0, 0]}

    def config(self):
        cfg = {**DEFAULTS, **core.settings.get()["ambilight"]}
        return {**cfg, "token": token(), "tv_id": tv_id()}

    def status(self):
        with self.lock:
            return dict(self.last)

    def _set(self, state, message):
        self.last = {"state": state, "message": message, "fps": 0, "bars": [0, 0, 0, 0]}

    def apply(self):
        """Start, stop or restart the worker so that it matches the settings."""
        with self.lock:
            self.failures = 0
            self._stop()
            self._start()

    def _start(self):
        cfg = self.config()
        if self.closed or not cfg.get("enabled"):
            return self._set("off", "Off")
        if not cfg["host"] and cfg["source"] != "bridge":
            return self._set("error", "Enter the address of the light controller")
        if cfg["output"] == "pulse_esp" and not cfg["token"]:
            return self._set("error", "Enter the TV token of the board")
        self._set("waiting", "Starting")
        env = core.gui_env()
        env.pop("ESP_TV_TOKEN", None)           # it travels on stdin, not in any environment or argument
        try:
            self.process = subprocess.Popen([sys.executable, "-m", "pulseos.ambilight_worker"], cwd=core.ROOT, env=env,
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            self.process.stdin.write(json.dumps(cfg) + "\n")
            self.process.stdin.flush()
        except OSError as e:
            return self._set("error", f"Cannot start the light sync: {e.strerror}")
        core.spawn(self._watch, self.process, name="ambilight")

    def _watch(self, process):
        for line in process.stdout:
            try:
                status = json.loads(line)
            except ValueError:
                continue
            with self.lock:
                if process is self.process:
                    self.last = status
                    if status.get("state") == "running":
                        self.failures = 0
        code = process.wait()
        with self.lock:
            if process is not self.process:
                return                          # stopped on purpose
            self.process = None
            if code == EXIT_FATAL:
                log.warning("light sync stopped: %s", self.last.get("message"))
                return
            self.failures += 1
            log.warning("light sync ended with status %s; restarting", code)
            self._set("waiting", "Restarting")
            self.timer = threading.Timer(min(60, self.RETRY * self.failures), self._retry)
            self.timer.daemon = True
            self.timer.start()

    def _retry(self):
        with self.lock:
            if self.process is None and not self.closed:
                self._start()

    def _stop(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        process, self.process = self.process, None
        if not process:
            return
        try:
            process.stdin.close()               # the worker disconnects from the board and exits
        except OSError:
            pass
        try:
            process.wait(4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    def test_layout(self, seconds=10):
        """Light the four sides in different colours. False when the sync is not running."""
        with self.lock:
            if not self.process:
                return False
            try:
                self.process.stdin.write(json.dumps({"test": seconds}) + "\n")
                self.process.stdin.flush()
            except OSError:
                return False
            return True

    def shutdown(self):
        with self.lock:
            self.closed = True
            self._stop()


controller = Controller()
