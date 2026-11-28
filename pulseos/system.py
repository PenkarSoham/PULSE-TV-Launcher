# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Thin wrappers around the Linux tools PULSE controls."""
import configparser
import os
import re
import shlex
import socket
import subprocess
from pathlib import Path

from . import core
from .core import log, run

HELPER = "/usr/local/sbin/pulse-helper"


def helper(*args, timeout=60):
    """Run the root helper installed by install.sh. Never prompts for a password."""
    if not os.path.exists(HELPER):
        return 127, "", "helper not installed (run ./install.sh)"
    return run(["sudo", "-n", HELPER, *args], timeout=timeout)


def power(kind):
    verb = {"shutdown": "poweroff", "restart": "reboot"}[kind]
    code, _, err = helper(verb)
    if code != 0:
        # logind lets the user of the active seat power off without a password.
        code, _, err = run(["systemctl", verb])
    if code != 0:
        log.error("%s failed: %s", verb, err.strip())
    return code == 0, err.strip()


# ---------- audio ----------

SINK = "@DEFAULT_AUDIO_SINK@"


def volume():
    code, out, _ = run(["wpctl", "get-volume", SINK], timeout=3, env=core.gui_env())
    m = re.search(r"Volume:\s*([\d.]+)", out)
    if code != 0 or not m:
        return {"available": False, "level": 0, "muted": False}
    return {"available": True, "level": round(float(m.group(1)) * 100), "muted": "[MUTED]" in out}


def set_volume(level=None, delta=None, mute=None):
    env = core.gui_env()
    if delta is not None:
        level = volume()["level"] + int(delta)
    if level is not None:
        level = max(0, min(100, int(level)))
        run(["wpctl", "set-volume", SINK, f"{level / 100:.2f}"], timeout=3, env=env)
        if mute is None:
            mute = False
    if mute is not None:
        run(["wpctl", "set-mute", SINK, "toggle" if mute == "toggle" else ("1" if mute else "0")], timeout=3, env=env)
    return volume()


def audio_outputs():
    env = core.gui_env()
    _, out, _ = run(["pactl", "list", "sinks"], timeout=5, env={**env, "LC_ALL": "C"})
    _, default, _ = run(["pactl", "get-default-sink"], timeout=3, env=env)
    sinks = []
    for block in out.split("Sink #")[1:]:
        name = re.search(r"^\s*Name: (.+)$", block, re.M)
        desc = re.search(r"^\s*Description: (.+)$", block, re.M)
        if name:
            sinks.append({"id": name.group(1), "name": desc.group(1) if desc else name.group(1),
                          "default": name.group(1) == default.strip()})
    return sinks


def set_audio_output(sink_id):
    if sink_id not in [s["id"] for s in audio_outputs()]:
        return False
    return run(["pactl", "set-default-sink", sink_id], env=core.gui_env())[0] == 0


# ---------- network ----------

def _split_terse(line):
    return [f.replace("\\:", ":").replace("\\\\", "\\") for f in re.split(r"(?<!\\):", line)]


def wifi_status():
    code, out, _ = run(["nmcli", "radio", "wifi"], timeout=4)
    enabled = code == 0 and out.strip() == "enabled"
    _, out, _ = run(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"], timeout=4)
    links = [_split_terse(l) for l in out.splitlines() if l]
    links = [{"name": l[0], "type": l[1]} for l in links if len(l) >= 3 and l[2] != "lo"]
    return {"enabled": enabled, "connections": links, "ip": ip_address()}


def wifi_networks(rescan=False):
    _, out, _ = run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                     "--rescan", "yes" if rescan else "auto"], timeout=20)
    seen = {}
    for line in out.splitlines():
        f = _split_terse(line)
        if len(f) >= 4 and f[1] and (f[1] not in seen or f[0] == "*"):
            seen[f[1]] = {"ssid": f[1], "signal": int(f[2] or 0), "secure": bool(f[3]), "active": f[0] == "*"}
    return sorted(seen.values(), key=lambda n: (not n["active"], -n["signal"]))


def wifi_connect(ssid, password=""):
    if not ssid or ssid.startswith("-"):
        return False, "invalid network name"
    cmd = ["nmcli", "device", "wifi", "connect", ssid]
    if password:
        cmd += ["password", password]
    code, out, err = run(cmd, timeout=45)
    return code == 0, (err or out).strip()


def wifi_radio(on):
    return run(["nmcli", "radio", "wifi", "on" if on else "off"])[0] == 0


def ip_address():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # no packets are sent for a UDP connect
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


# ---------- bluetooth ----------

def bluetooth_status():
    code, out, _ = run(["bluetoothctl", "show"], timeout=5)
    powered = code == 0 and "Powered: yes" in out
    devices = []
    if powered:
        _, connected, _ = run(["bluetoothctl", "devices", "Connected"], timeout=5)
        on = {l.split()[1] for l in connected.splitlines() if l.startswith("Device ")}
        _, all_devices, _ = run(["bluetoothctl", "devices"], timeout=5)
        for line in all_devices.splitlines():
            parts = line.split(" ", 2)
            if len(parts) == 3 and parts[0] == "Device":
                devices.append({"mac": parts[1], "name": parts[2], "connected": parts[1] in on})
    return {"powered": powered, "devices": devices[:30]}


def bluetooth_power(on):
    if on:
        run(["rfkill", "unblock", "bluetooth"])
    return run(["bluetoothctl", "power", "on" if on else "off"], timeout=8)[0] == 0


def bluetooth_device(mac, action):
    if not re.fullmatch(r"[0-9A-Fa-f:]{17}", mac or "") or action not in ("connect", "disconnect", "pair", "trust", "remove"):
        return False
    return run(["bluetoothctl", action, mac], timeout=30)[0] == 0


def bluetooth_scan():
    run(["bluetoothctl", "--timeout", "8", "scan", "on"], timeout=15)
    return bluetooth_status()


# ---------- health ----------

def memory():
    info = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, value = line.split(":")
            info[key] = int(value.split()[0]) * 1024
    except (OSError, ValueError):
        return {"total": 0, "used": 0}
    return {"total": info.get("MemTotal", 0), "used": info.get("MemTotal", 0) - info.get("MemAvailable", 0)}


def temperature():
    try:
        return round(int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000, 1)
    except (OSError, ValueError):
        return None


def throttled():
    _, out, _ = run(["vcgencmd", "get_throttled"], timeout=3)
    m = re.search(r"=(0x[0-9a-fA-F]+)", out)
    return int(m.group(1), 16) if m else 0


# ---------- display ----------

def configure_display():
    """PULSE runs its own screensaver, so X's blanking is controlled here."""
    s = core.settings.get()
    env = core.gui_env()
    minutes = 0 if s["caffeine"] else int(s["screen_off_minutes"])
    run(["xset", "s", "off"], env=env)
    run(["xset", "s", "noblank"], env=env)
    if minutes:
        run(["xset", "+dpms"], env=env)
        run(["xset", "dpms", str(minutes * 60), str(minutes * 60), str(minutes * 60)], env=env)
    else:
        run(["xset", "-dpms"], env=env)


def screen(on):
    env = core.gui_env()
    if on:
        run(["xset", "dpms", "force", "on"], env=env)
        configure_display()
    else:
        run(["xset", "+dpms"], env=env)
        run(["xset", "dpms", "force", "off"], env=env)


# ---------- native Linux apps ----------

DESKTOP_DIRS = [Path("/usr/share/applications"), Path("/usr/local/share/applications"),
                Path.home() / ".local/share/applications", Path("/var/lib/flatpak/exports/share/applications")]


def installed_apps():
    apps = {}
    for folder in DESKTOP_DIRS:
        for path in sorted(folder.glob("*.desktop")) if folder.is_dir() else []:
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                parser.read(path, encoding="utf-8")
                entry = parser["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError):
                continue
            if entry.get("NoDisplay", "false").lower() == "true" or entry.get("Terminal", "false").lower() == "true":
                continue
            if entry.get("Type") == "Application" and entry.get("Exec") and entry.get("Name"):
                apps[path.name] = {"desktop": path.name, "name": entry["Name"], "exec": entry["Exec"],
                                   "icon": entry.get("Icon", "")}
    return sorted(apps.values(), key=lambda a: a["name"].lower())


def icon_file(name):
    if not name:
        return None
    if os.path.isabs(name):
        return Path(name) if os.path.isfile(name) else None
    bases = [Path("/usr/share/icons/hicolor"), Path("/usr/share/pixmaps")]
    for size in ("scalable", "256x256", "128x128", "96x96", "64x64", "48x48"):
        for ext in (".svg", ".png"):
            p = bases[0] / size / "apps" / (name + ext)
            if p.is_file():
                return p
    for ext in (".svg", ".png"):
        p = bases[1] / (name + ext)
        if p.is_file():
            return p
    return None


_native = None


def launch_native(desktop_name):
    """Launch a program from its .desktop file; clients can only choose which file."""
    global _native
    entry = next((a for a in installed_apps() if a["desktop"] == desktop_name), None)
    if not entry:
        return False
    argv = [a for a in shlex.split(entry["exec"]) if not re.fullmatch(r"%[a-zA-Z]", a)]
    close_native()
    try:
        _native = subprocess.Popen(argv, env=core.gui_env(), start_new_session=True,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log.error("cannot launch %s: %s", desktop_name, e)
        return False
    return True


def native_running():
    return _native is not None and _native.poll() is None


def close_native():
    global _native
    if native_running():
        try:
            os.killpg(_native.pid, 15)
            _native.wait(4)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(_native.pid, 9)
            except ProcessLookupError:
                pass
    _native = None
