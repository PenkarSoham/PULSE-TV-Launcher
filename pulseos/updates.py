# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""System (apt) and PULSE (git) updates."""
import os
import re
import sys
import time
from pathlib import Path

from . import core, system
from .core import ROOT, events, log, run

STATUS_FILE = Path("/run/pulse-upgrade/status")
UPGRADABLE = re.compile(r"^([^/\s]+)/\S+\s+(\S+)\s+\S+\s+\[upgradable from: ([^\]]+)\]")


def parse_upgradable(output):
    return [{"name": m.group(1), "new": m.group(2), "old": m.group(3)}
            for m in map(UPGRADABLE.match, output.splitlines()) if m]


def parse_status(text):
    """Turn the helper's apt Status-Fd stream into a progress report."""
    state, percent, message = "running", 0, "Preparing"
    for line in text.splitlines():
        parts = line.split(":", 3)
        if parts[0] in ("dlstatus", "pmstatus") and len(parts) == 4:
            try:
                value = float(parts[2])
            except ValueError:
                continue
            # Downloading is the first 30 %, installing the rest.
            percent = max(percent, value * 0.3 if parts[0] == "dlstatus" else 30 + value * 0.7)
            message = parts[3].strip()
        elif line.startswith("pulse:done:"):
            ok = line.split(":")[2] == "0"
            state, percent = ("done" if ok else "failed"), (100 if ok else percent)
            message = "Update complete" if ok else "The update stopped with an error"
    return {"state": state, "percent": round(percent), "message": message}


class Updates:
    def __init__(self):
        self.available = []
        self.checked = 0
        self.checking = False
        self.error = ""
        self.app = {"behind": 0, "log": [], "error": "", "busy": False}

    def status(self):
        progress = {"state": "idle", "percent": 0, "message": ""}
        try:
            progress = parse_status(STATUS_FILE.read_text(errors="replace"))
            if progress["state"] == "running" and not self._unit_active():
                # The unit may have finished between the two checks, so read again.
                progress = parse_status(STATUS_FILE.read_text(errors="replace"))
                if progress["state"] == "running":
                    progress.update(state="failed", message="The update was interrupted")
        except OSError:
            pass
        snoozed = time.time() < core.settings.get()["update_snooze_until"]
        return {"packages": self.available, "checked": self.checked, "checking": self.checking, "error": self.error,
                "progress": progress, "snoozed": snoozed, "app": dict(self.app),
                "reboot_required": os.path.exists("/var/run/reboot-required") or self._kernel_changed(),
                "helper": os.path.exists(system.HELPER)}

    def _unit_active(self):
        return run(["systemctl", "is-active", "pulse-upgrade.service"], timeout=5)[1].strip() in ("active", "activating")

    def _kernel_changed(self):
        # Raspberry Pi OS removes the running kernel's modules only after an upgrade.
        return not os.path.isdir(f"/lib/modules/{os.uname().release}")

    def check(self, refresh=True):
        if self.checking:
            return
        self.checking, self.error = True, ""
        try:
            if refresh:
                code, _, err = system.helper("apt-update", timeout=300)
                if code != 0:
                    self.error = ("Showing the last known list. " + (err.strip().splitlines() or ["Refresh failed"])[-1])[:200]
            code, out, err = run(["apt", "list", "--upgradable"], timeout=120, env={**os.environ, "LC_ALL": "C"})
            if code == 0:
                self.available = parse_upgradable(out)
                self.checked = int(time.time())
            else:
                self.error = err.strip()[-200:]
        finally:
            self.checking = False
        if self.available:
            events.push("updates", count=len(self.available))

    def apply(self):
        if self.status()["progress"]["state"] == "running":
            return True, ""
        code, _, err = system.helper("apt-upgrade", timeout=60)
        if code != 0:
            return False, err.strip()[-250:]
        core.spawn(self._follow, name="upgrade-follow")
        return True, ""

    def _follow(self):
        time.sleep(3)
        while self.status()["progress"]["state"] == "running":
            time.sleep(3)
        self.check(refresh=False)

    def snooze(self, hours):
        core.settings.update({"update_snooze_until": int(time.time() + max(1, min(720, int(hours))) * 3600)})

    # -- PULSE itself --
    def _git(self, *args, timeout=60):
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        return run(["git", "-C", str(ROOT), *args], timeout=timeout, env=env)

    def check_app(self):
        code, _, err = self._git("fetch", "--quiet")
        if code != 0:
            self.app["error"] = err.strip()[-200:] or "Not a git checkout"
            return self.app
        _, count, _ = self._git("rev-list", "--count", "HEAD..@{upstream}")
        _, changes, _ = self._git("log", "--pretty=%s", "-10", "HEAD..@{upstream}")
        self.app.update(behind=int(count.strip() or 0), log=changes.splitlines(), error="")
        return self.app

    def apply_app(self, restart):
        if self.app["busy"]:
            return
        self.app.update(busy=True, error="")
        try:
            _, dirty, _ = self._git("status", "--porcelain", "--untracked-files=no")
            if dirty.strip():
                self.app["error"] = "PULSE files were edited locally; update with git by hand."
                return
            code, _, err = self._git("pull", "--ff-only", "--quiet", timeout=180)
            if code != 0:
                self.app["error"] = err.strip()[-200:]
                return
            code, _, err = run([sys.executable, "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.txt")], timeout=900)
            if code != 0:
                self.app["error"] = err.strip()[-200:]
                return
            log.info("PULSE updated; restarting")
            restart()
        finally:
            self.app["busy"] = False


updates = Updates()
