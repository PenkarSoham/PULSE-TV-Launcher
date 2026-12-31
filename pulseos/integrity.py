# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Unclean-shutdown detection and the system integrity check.

A session marker is written at every start. Only PULSE's own power buttons mark it
clean. If the next boot finds it still dirty, the Pi lost power or was switched
off another way, and a full check runs before the user continues.
"""
import json
import os
import py_compile
import re
import threading
import time
from pathlib import Path

from . import core, system
from .core import DATA, ROOT, log, run

PACKAGE = re.compile(r"^[a-z0-9][a-z0-9+.\-]+(:[a-z0-9]+)?$")
CRITICAL = ("chromium", "cec-utils", "libcec7", "python3-minimal", "network-manager", "systemd", "xserver-xorg-core")


def boot_id():
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return "unknown"


class SessionGuard:
    def __init__(self, path=None, current_boot=None):
        self.path = Path(path or DATA / "session.json")
        self.boot = current_boot or boot_id()
        self.lock = threading.Lock()

    def _read(self):
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return None
        except (ValueError, OSError):
            return {"boot": "", "clean": False}  # a torn marker is itself evidence

    def _write(self, data):
        core.write_atomic(self.path, json.dumps(data))

    def start(self):
        """Call once at startup. Returns True while an integrity check is owed."""
        with self.lock:
            old = self._read()
            pending = bool(old and old.get("pending"))
            if old and old.get("boot") != self.boot and not old.get("clean"):
                pending = True
            self._write({"boot": self.boot, "clean": False, "pending": pending, "started": int(time.time())})
            return pending

    def _patch(self, **changes):
        with self.lock:
            data = self._read() or {"boot": self.boot}
            data.update(changes)
            self._write(data)

    def mark_clean(self):
        self._patch(clean=True, boot=self.boot)

    def mark_running(self):
        self._patch(clean=False, boot=self.boot)

    def resolve(self):
        self._patch(pending=False)

    def pending(self):
        return bool((self._read() or {}).get("pending"))


guard = SessionGuard()


def program_files(root):
    """The files PULSE cannot work without that are never meant to be empty."""
    patterns = ("web/**/*.html", "web/**/*.js", "web/**/*.css", "remote/www/*.*", "static/**/*.png")
    return [p for pattern in patterns for p in Path(root).glob(pattern) if p.is_file()]


def restore_empty_files(root=ROOT):
    """A power cut can leave files that were just written (by an update) empty. Git still has them: put them back.
    Only empty files are touched, so a local edit is never overwritten."""
    if not (Path(root) / ".git").is_dir():
        return []
    code, out, _ = run(["git", "-C", str(root), "diff", "--name-only", "-z"], timeout=30)
    empty = [f for f in out.split("\0") if f and (Path(root) / f).is_file() and not (Path(root) / f).stat().st_size]
    if code != 0 or not empty:
        return []
    code, _, err = run(["git", "-C", str(root), "checkout", "--", *empty], timeout=60)
    if code != 0:
        log.error("could not restore empty files: %s", err.strip()[-200:])
        return []
    os.sync()
    return empty


def parse_verify(output):
    """Packaged files that are missing or altered. Config files and unreadable files are ignored."""
    problems = []
    for line in output.splitlines():
        m = re.match(r"^(missing|[?.0-9SMDLUGTP]{9})\s+(?:([cdglr])\s+)?(/.*?)(?: \(.*\))?$", line)
        if not m or m.group(2) == "c":
            continue
        flags, path = m.group(1), m.group(3)
        if path.startswith(("/usr/share/doc/", "/usr/share/man/", "/usr/share/locale/")):
            continue
        if flags == "missing":
            if os.access(os.path.dirname(path), os.R_OK | os.X_OK) and not os.path.lexists(path):
                problems.append({"path": path, "state": "missing"})
        elif flags[2] == "5" and os.access(path, os.R_OK):
            problems.append({"path": path, "state": "changed"})
    return problems


class IntegrityCheck:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"running": False, "finished": False, "progress": 0, "step": "", "results": [],
                      "broken": [], "unclean": False, "repairing": False, "skipped": False}

    def status(self):
        with self.lock:
            return json.loads(json.dumps(self.state))

    def _set(self, **kw):
        with self.lock:
            self.state.update(kw)

    def _result(self, name, status, detail):
        with self.lock:
            self.state["results"].append({"name": name, "status": status, "detail": detail})

    def start(self):
        with self.lock:
            if self.state["running"] or self.state["repairing"]:
                return False
            self.state.update(running=True, finished=False, progress=0, results=[], broken=[], skipped=False)
        core.spawn(self._run, name="integrity")
        return True

    def _run(self):
        steps = [("Root filesystem", self._filesystem, 5), ("Kernel disk log", self._kernel, 8),
                 ("Free space", self._space, 10), ("Power and temperature", self._hardware, 12),
                 ("Package database", self._packages, 18), ("PULSE files", self._pulse, 22),
                 ("System services", self._services, 26), ("Key system files", self._verify, 100)]
        try:
            for name, fn, end in steps:
                self._set(step=name)
                try:
                    fn(name)
                except Exception as e:
                    log.exception("integrity step %s", name)
                    self._result(name, "warn", f"Could not complete: {e}")
                self._set(progress=end)
        finally:
            self._set(running=False, finished=True, progress=100, step="Finished")
            core.write_atomic(DATA / "integrity-report.json",
                              json.dumps({"time": int(time.time()), **self.status()}, indent=2))

    def _filesystem(self, name):
        for line in Path("/proc/mounts").read_text().splitlines():
            _, mount, fstype, options = line.split()[:4]
            if mount == "/":
                if "ro" in options.split(","):
                    return self._result(name, "fail", "The system disk is read-only. Back up data and check the disk.")
                return self._result(name, "ok", f"Mounted read-write ({fstype})")

    def _kernel(self, name):
        code, out, _ = run(["journalctl", "-k", "-b", "--no-pager", "-o", "cat"], timeout=10)
        if code != 0 or not out.strip():
            return self._result(name, "warn", "The kernel log is not readable")
        errors = [l for l in out.splitlines()
                  if re.search(r"EXT4-fs error|I/O error|Buffer I/O|corrupt|FAT-fs.*(error|not properly)", l, re.I)]
        if any("EXT4-fs error" in l or "I/O error" in l for l in errors):
            return self._result(name, "fail", errors[-1][:200])
        if errors:
            return self._result(name, "warn", errors[-1][:200])
        if re.search(r"EXT4-fs.*(recovery complete|orphan cleanup)", out):
            return self._result(name, "ok", "Unfinished writes were recovered from the journal; no errors")
        self._result(name, "ok", "No disk errors since boot")

    def _space(self, name):
        for mount in ("/", "/boot/firmware"):
            if not os.path.isdir(mount):
                continue
            s = os.statvfs(mount)
            free = s.f_bavail * s.f_frsize
            status = "fail" if free < 50 * 2**20 else "warn" if mount == "/" and free < 2**30 else "ok"
            self._result(f"{name} {mount}", status, f"{free / 2**30:.1f} GB free")

    def _hardware(self, name):
        flags, temp = system.throttled(), system.temperature()
        if flags & 0x1:
            self._result(name, "fail", "Under-voltage right now. Use the official Raspberry Pi power supply.")
        elif flags & 0x10000:
            self._result(name, "warn", "Under-voltage happened since boot. Check the power supply.")
        elif temp and temp > 80:
            self._result(name, "warn", f"CPU is hot: {temp} °C")
        else:
            self._result(name, "ok", f"Power good, CPU {temp} °C")

    def _packages(self, name):
        code, out, err = run(["dpkg", "--audit"], timeout=60)
        if out.strip() or code != 0:
            return self._result(name, "fail", "Some packages are half-installed. Choose Repair.")
        self._result(name, "ok", "All packages are fully configured")

    def _pulse(self, name):
        bad = []
        for path in (ROOT / "pulseos").glob("*.py"):
            try:
                py_compile.compile(str(path), cfile=str(DATA / "cache" / "check.pyc"), doraise=True)
            except py_compile.PyCompileError:
                bad.append(path.name)
        for path in program_files(ROOT):
            if path.stat().st_size == 0:
                bad.append(str(path.relative_to(ROOT)))
        if bad:
            return self._result(name, "fail", "Damaged: " + ", ".join(bad) + ". Reinstall PULSE.")
        restored = [s.path.name for s in (core.settings, core.apps_store, core.profiles, core.secrets_store) if s.recovered]
        if restored:
            return self._result(name, "warn", "Restored from backup or defaults: " + ", ".join(restored))
        self._result(name, "ok", "Program files and saved data are intact")

    def _services(self, name):
        _, out, _ = run(["systemctl", "--failed", "--no-legend", "--plain"], timeout=20)
        failed = [l.split()[0] for l in out.splitlines() if l.strip()]
        if failed:
            return self._result(name, "warn", "Failed: " + ", ".join(failed[:6]))
        self._result(name, "ok", "No failed services")

    def _verify(self, name):
        """Compare the files of the few packages the TV box cannot run without with their checksums.

        Checking every installed package used to take many minutes; the packages in CRITICAL are what matters
        for booting, the screen, the network and the remote, and they verify in seconds."""
        _, out, _ = run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}\t${binary:Package}\n"], timeout=30)
        installed = [p for s, _, p in (l.partition("\t") for l in out.splitlines()) if s.startswith("ii")]
        packages = [p for p in installed if p.split(":")[0] in CRITICAL]
        if not packages:
            return self._result(name, "warn", "Could not list the key system packages")
        broken, files = set(), []
        for i, package in enumerate(packages, 1):
            self._set(step=f"{name}: {i} of {len(packages)}", progress=26 + int(73 * i / len(packages)))
            problems = parse_verify(run(["dpkg", "--verify", package], timeout=120)[1])
            if problems:
                broken.add(package)
                files += problems
        self._set(broken=sorted(broken))
        if not broken:
            return self._result(name, "ok", f"{len(packages)} key packages verified")
        self._result(name, "fail", f"{len(files)} file(s) differ from their package: {', '.join(sorted(broken)[:8])}. Choose Repair.")

    def repair(self):
        with self.lock:
            if self.state["running"] or self.state["repairing"]:
                return False
            self.state.update(repairing=True, step="Repairing")
            broken = [p for p in self.state["broken"] if PACKAGE.match(p)]

        def work():
            try:
                code, _, err = system.helper("repair", *broken, timeout=1800)
                if code != 0:
                    self._result("Repair", "fail", err.strip()[-250:] or "Repair failed")
                    self._set(repairing=False, step="Finished")
                    return
                self._set(repairing=False)
                self.start()
            except Exception as e:
                log.exception("repair")
                self._set(repairing=False, step=str(e))

        core.spawn(work, name="repair")
        return True

    def skip(self):
        """Leave the owed check for the next start; do not ask again until then."""
        if self.state["running"] or self.state["repairing"]:
            return False
        self._set(skipped=True)
        return True

    def acknowledge(self):
        if self.state["running"] or self.state["repairing"]:
            return False
        guard.resolve()
        self._set(unclean=False)
        return True


check = IntegrityCheck()
