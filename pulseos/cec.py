# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""HDMI-CEC bridge: a supervised cec-client that survives slow or absent TVs.

Raw CEC traffic is parsed (opcode 44 pressed, 45 released) rather than libcec's
log wording, which gives exact key codes and reliable press/release events.
"""
import re
import subprocess
import threading
import time
from pathlib import Path

from . import core
from .core import log, run

CODES = {
    0x00: "ok", 0x01: "up", 0x02: "down", 0x03: "left", 0x04: "right", 0x09: "home", 0x0A: "menu",
    0x0B: "contents", 0x0D: "back", 0x10: "menu", 0x11: "contents", 0x30: "channelup", 0x31: "channeldown",
    0x35: "info", 0x40: "power", 0x41: "volup", 0x42: "voldown", 0x43: "mute", 0x44: "play", 0x45: "stop",
    0x46: "pause", 0x48: "rewind", 0x49: "forward", 0x4A: "eject", 0x4B: "forward", 0x4C: "rewind",
    0x53: "guide", 0x71: "blue", 0x72: "red", 0x73: "green", 0x74: "yellow", 0x60: "play", 0x61: "playpause",
    **{0x20 + n: str(n) for n in range(10)},
}
TRAFFIC = re.compile(r">>\s+((?:[0-9a-fA-F]{2})(?::[0-9a-fA-F]{2})*)")


def parse_traffic(line):
    """Return (initiator, opcode, [params]) for an incoming CEC frame, else None."""
    m = TRAFFIC.search(line)
    if not m:
        return None
    data = [int(b, 16) for b in m.group(1).split(":")]
    if len(data) < 2:
        return None
    return data[0] >> 4, data[1], data[2:]


def keyboard_ids(listing, name):
    """X input ids of a keyboard. Names are shared with a pointer and prefixes stop
    matching once a device is disabled ("floating"), so ids are looked up each time."""
    return re.findall(rf"{re.escape(name)}\s+id=(\d+)\s+\[(?:slave\s+keyboard|floating slave)", listing)


def connected_adapters():
    """CEC adapters, those whose HDMI port has a display first."""
    found = []
    for dev in sorted(Path("/dev").glob("cec[0-9]*")):
        index = int(dev.name[3:])
        statuses = list(Path("/sys/class/drm").glob(f"card*-HDMI-A-{index + 1}/status"))
        connected = any(s.read_text().strip() == "connected" for s in statuses)
        found.append((not connected, str(dev), connected))
    return [(dev, connected) for _, dev, connected in sorted(found)]


def physical_address(device):
    _, out, _ = run(["cec-ctl", "-d", device], timeout=6)
    m = re.search(r"Physical Address\s*:\s*([0-9a-f.]+)", out)
    return m.group(1) if m else ""


class CecBridge:
    def __init__(self):
        self.on_key = lambda name, code, pressed: None
        self.on_standby = lambda: None
        self.proc = None
        self.stop = threading.Event()
        self.restart = threading.Event()
        self.state = {"state": "starting", "detail": "Starting", "device": "", "last_key": "", "last_seen": 0}
        self._write = threading.Lock()
        self._topology = (0, {}, "")
        self._pressed = None

    def status(self):
        return dict(self.state)

    def _set(self, state, detail, device=""):
        if (state, detail) != (self.state["state"], self.state["detail"]):
            log.info("CEC %s: %s", state, detail)
        self.state.update(state=state, detail=detail, device=device)

    def run(self):
        delay = 2
        while not self.stop.is_set():
            self.restart.clear()
            if not core.which("cec-client"):
                self._set("error", "cec-utils is not installed")
                self.stop.wait(60)
                continue
            adapters = connected_adapters()
            if not adapters:
                self._set("error", "No CEC adapter found")
                self.stop.wait(15)
                continue
            device, connected = adapters[0]
            if not connected:
                self._set("waiting", "No display on HDMI", device)
                self.stop.wait(5)
                continue
            if physical_address(device) in ("f.f.f.f",):
                # Common right after boot: the TV has not published its address yet.
                self._set("waiting", "Waiting for the TV to report its HDMI address", device)
                self.stop.wait(5)
                continue
            started = time.time()
            self._session(device)
            if self.stop.is_set():
                break
            delay = 2 if time.time() - started > 60 else min(delay * 2, 30)
            if not self.restart.is_set():
                self._set("error", f"CEC client stopped; retrying in {delay}s", device)
                self.restart.wait(delay)

    def _session(self, device):
        cmd = ["stdbuf", "-oL", "cec-client", "-d", "8", "-t", "p", "-o", "PULSE", device]
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, text=True, bufsize=1, errors="replace")
        except OSError as e:
            self._set("error", str(e), device)
            return
        self._set("active", "Listening to the TV remote", device)
        core.spawn(self._scan, name="cec-scan")
        # The kernel also exposes the remote as an X keyboard; disable it to avoid double presses.
        self._kernel_keyboard(device, False)
        core.spawn(self._greet, name="cec-greet")
        core.spawn(self._watch_hotplug, self.proc, device, name="cec-hotplug")
        try:
            for line in self.proc.stdout:
                self.handle_line(line)
        finally:
            if self.proc.poll() is None:
                self.proc.terminate()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self._kernel_keyboard(device, True)

    def _kernel_keyboard(self, device, enabled):
        name = f"vc4-hdmi-{device[len('/dev/cec'):]}"
        env = core.gui_env()
        _, listing, _ = run(["xinput", "list"], timeout=5, env=env)
        for ident in keyboard_ids(listing, name):
            code, _, err = run(["xinput", "enable" if enabled else "disable", ident], timeout=5, env=env)
            if code != 0:
                log.warning("xinput could not change %s: %s", name, err.strip()[:150])

    def handle_line(self, line):
        frame = parse_traffic(line)
        if not frame:
            return
        initiator, opcode, params = frame
        self.state["last_seen"] = int(time.time())
        if opcode == 0x44 and params:
            name = CODES.get(params[0], f"key{params[0]:02x}")
            self.state["last_key"] = f"{name} (0x{params[0]:02x})"
            self._pressed = (name, params[0])
            self.on_key(name, params[0], True)
        elif opcode in (0x45, 0x8B):
            held = self._pressed
            if held:
                self._pressed = None
                self.on_key(held[0], held[1], False)
        elif opcode == 0x36 and initiator == 0:
            self.on_standby()

    def _greet(self):
        time.sleep(4)
        if core.settings.get()["cec_turn_on_tv"]:
            self.send("on 0")
            time.sleep(1)
            self.send("as")

    def _watch_hotplug(self, proc, device):
        while proc.poll() is None and not self.stop.wait(5):
            adapters = connected_adapters()
            if not adapters or adapters[0] != (device, True):
                self.restart.set()
                proc.terminate()
                return

    def send(self, command):
        proc = self.proc
        if not proc or proc.poll() is not None:
            return False
        try:
            with self._write:
                proc.stdin.write(command + "\n")
                proc.stdin.flush()
            return True
        except OSError:
            return False

    def reconnect(self):
        self.restart.set()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def tv_power(self, on):
        if on:
            return self.send("on 0") and self.send("as")
        return self.send("standby 0")

    def _scan(self):
        """Ask the bus which devices are present. Slow, so it runs in the background."""
        device = self.state["device"] or "/dev/cec0"
        _, out, _ = run(["cec-ctl", "-d", device, "-S"], timeout=10)
        found = {m.group(1): m.group(2).strip() for m in re.finditer(r"(\d\.\d\.\d\.\d):\s*(.+)", out)}
        self._topology = (time.time(), found, physical_address(device))

    def inputs(self):
        """HDMI ports, annotated with whatever CEC devices answered the last scan."""
        scanned, found, mine = self._topology
        if time.time() - scanned > 30:
            self._topology = (time.time(), found, mine)
            core.spawn(self._scan, name="cec-scan")
        saved = core.settings.get()["inputs"]
        result = []
        for addr in sorted({f"{n}.0.0.0" for n in range(1, 5)} | {a for a in found if a != "0.0.0.0"}):
            custom = saved.get(addr, {})
            port = f"HDMI {addr.split('.')[0]}"
            label = "PULSE" if addr == mine else found.get(addr, "")
            result.append({"address": addr, "name": custom.get("name") or label or port, "port": port,
                           "hidden": bool(custom.get("hidden")), "current": addr == mine})
        return result

    def switch_input(self, address):
        m = re.fullmatch(r"([0-9a-f])\.([0-9a-f])\.([0-9a-f])\.([0-9a-f])", address or "")
        if not m:
            return False
        a, b, c, d = m.groups()
        if address == physical_address(self.state["device"] or "/dev/cec0"):
            return self.send("as")
        return self.send(f"tx 1f:82:{a}{b}:{c}{d}")

    def shutdown(self):
        self.stop.set()
        self.reconnect()
        if self.state["device"]:  # give the remote back to the desktop before exiting
            self._kernel_keyboard(self.state["device"], True)


bridge = CecBridge()
