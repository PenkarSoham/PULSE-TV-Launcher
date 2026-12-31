# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""System (apt) updates, and PULSE updates from its public GitHub releases.

Release channels (see docs/RELEASES.md): "releases" gets stable releases only; "debug-releases" also gets
pre-releases. A release is compulsory when its notes carry  <!-- pulse-update: {"compulsory": true} -->
(the release workflow writes it from release.json); PULSE then locks the launcher until it is installed."""
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

from . import __version__, core, system
from .core import ROOT, events, log, run

RELEASE_REPO = os.environ.get("PULSE_UPDATE_REPO", "PenkarSoham/PULSE-TV-Launcher")
# Forks and local tests can point these somewhere else.
RELEASES_API = os.environ.get("PULSE_RELEASES_API", f"https://api.github.com/repos/{RELEASE_REPO}/releases")
RELEASES_GIT = os.environ.get("PULSE_RELEASES_GIT", f"https://github.com/{RELEASE_REPO}.git")
CHANNELS = ("releases", "debug-releases")
# A development copy can turn the lock off (PULSE_UPDATE_LOCK=0); it still shows the update.
LOCK = os.environ.get("PULSE_UPDATE_LOCK", "1") != "0"
TAG = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:-debug\.(\d+))?")
MARKER = re.compile(r"<!--\s*pulse-update:\s*(\{.*?\})\s*-->", re.S)


def version_key(tag):
    """Sortable key for v1.2.3 (stable) and v1.2.3-debug.N (pre-release, older than v1.2.3), else None."""
    m = TAG.fullmatch(tag or "")
    if not m:
        return None
    major, minor, patch, debug = m.groups()
    return (int(major), int(minor), int(patch), 0 if debug else 1, int(debug or 0))


def release_info(raw):
    """A GitHub release as PULSE sees it, or None for drafts and tags that are not PULSE versions."""
    tag = raw.get("tag_name") or ""
    key = version_key(tag)
    if raw.get("draft") or key is None:
        return None
    body = raw.get("body") or ""
    meta = {}
    m = MARKER.search(body)
    if m:
        try:
            meta = json.loads(m.group(1))
        except ValueError:
            meta = {}
    return {"tag": tag, "key": key, "name": raw.get("name") or tag, "debug": key[3] == 0 or bool(raw.get("prerelease")),
            "compulsory": isinstance(meta, dict) and meta.get("compulsory") is True,
            "notes": MARKER.sub("", body).strip()[:3000], "published": raw.get("published_at") or ""}


def plan(releases, current, channel):
    """Releases newer than `current` that the channel receives, newest first, and whether any is compulsory.
    A compulsory release counts even when a newer optional one exists: installing the newest includes it."""
    now = version_key(current) or (0, 0, 0, 0, 0)
    newer = [r for r in releases if r and r["key"] > now and (channel == "debug-releases" or not r["debug"])]
    newer.sort(key=lambda r: r["key"], reverse=True)
    return newer, any(r["compulsory"] for r in newer)


def public(release):
    return release and {k: v for k, v in release.items() if k != "key"}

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
        self.app = {"behind": 0, "log": [], "error": "", "busy": False, "current": f"v{__version__}", "channel": "releases",
                    "latest": None, "compulsory": False, "required": False, "downloaded": "", "checked": 0, "git": True}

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

    # -- PULSE itself: GitHub releases --
    def current_version(self):
        """The release tag this checkout is on, or the version in the code for an untagged checkout."""
        code, out, _ = self._git("describe", "--tags", "--exact-match", "HEAD", timeout=10)
        tag = out.strip() if code == 0 else ""
        return tag if version_key(tag) else f"v{__version__}"

    def _git(self, *args, timeout=60):
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        return run(["git", "-C", str(ROOT), *args], timeout=timeout, env=env)

    def check_app(self):
        """Look for newer releases on the chosen channel and download the newest in the background."""
        channel = core.settings.get()["update_channel"]
        current = self.current_version()
        self.app.update(current=current, channel=channel, git=(ROOT / ".git").exists())
        try:
            r = requests.get(RELEASES_API, params={"per_page": 30},
                             headers={"Accept": "application/vnd.github+json", "User-Agent": f"PULSE-TV-Launcher/{__version__}"},
                             timeout=20)
            r.raise_for_status()
            raw = r.json()
            if not isinstance(raw, list):
                raise ValueError("unexpected reply")
        except (requests.RequestException, ValueError) as e:
            log.warning("release check failed: %s", type(e).__name__)
            self.app["error"] = "Could not reach the PULSE releases on GitHub"
            return self.app
        newer, compulsory = plan([release_info(x) for x in raw if isinstance(x, dict)], current, channel)
        latest = newer[0] if newer else None
        self.app.update(behind=len(newer), log=[x["name"] for x in newer[:10]], error="", checked=int(time.time()),
                        latest=public(latest), compulsory=compulsory, required=compulsory and LOCK)
        if latest:
            log.info("PULSE %s is available (%s)", latest["tag"], "compulsory" if compulsory else "optional")
            if self.app["git"] and self.app["downloaded"] != latest["tag"]:
                self.download(latest["tag"])
            events.push("app_update", tag=latest["tag"], compulsory=compulsory)
        return self.app

    def download(self, tag):
        """Fetch the release tag so installing it later needs no waiting."""
        if not version_key(tag):
            return False
        code, _, err = self._git("fetch", "--quiet", "--no-tags", "--force", RELEASES_GIT,
                                 f"+refs/tags/{tag}:refs/tags/{tag}", timeout=900)
        if code != 0:
            self.app["error"] = "Download failed: " + (err.strip().splitlines() or ["git fetch failed"])[-1][:160]
            log.warning("downloading PULSE %s failed: %s", tag, err.strip()[-300:])
            return False
        self.app["downloaded"] = tag
        log.info("downloaded PULSE %s", tag)
        return True

    def apply_app(self, restart):
        """Switch this checkout to the newest release, install its packages and restart PULSE.
        Any failure puts the previous version back."""
        if self.app["busy"]:
            return
        latest = self.app.get("latest")
        if not latest:
            self.app["error"] = "PULSE is up to date"
            return
        tag = latest["tag"]
        self.app.update(busy=True, error="")
        try:
            if not self.app["git"]:
                self.app["error"] = "This copy of PULSE was not installed with git; download the release from GitHub."
                return
            _, dirty, _ = self._git("status", "--porcelain", "--untracked-files=no")
            if dirty.strip():
                self.app["error"] = "PULSE files were edited locally; update with git by hand."
                return
            if self.app["downloaded"] != tag and not self.download(tag):
                return
            _, before, _ = self._git("rev-parse", "HEAD")
            code, branch, _ = self._git("symbolic-ref", "--short", "-q", "HEAD")
            back = branch.strip() if code == 0 and branch.strip() else before.strip()
            code, _, err = self._git("-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", f"refs/tags/{tag}")
            if code != 0:
                self.app["error"] = err.strip()[-200:] or "Could not switch to the new version"
                return
            code, _, err = run([sys.executable, "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.txt")], timeout=900)
            if code != 0:
                self._git("checkout", "--quiet", back)
                self.app["error"] = ("Installing packages failed, so the previous version was kept: "
                                     + (err.strip().splitlines() or ["pip failed"])[-1][:160])
                log.warning("PULSE %s package install failed; kept %s", tag, back)
                return
            os.sync()   # a power cut right after an update must not leave the new files empty
            log.info("PULSE updated from %s to %s; restarting", self.app.get("current"), tag)
            restart()
        finally:
            self.app["busy"] = False

updates = Updates()
