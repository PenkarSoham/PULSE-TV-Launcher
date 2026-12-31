# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Third-party add-ons (.pulseaddon files).

An add-on is a ZIP with a manifest.json and a Python entry point that returns a Flask blueprint.
PULSE mounts it under /addon/<id>/, puts a tile on the Home dock, lets it report Continue Watching
items, and can search or play inside it by voice. PULSE core knows nothing about any one add-on.

Add-ons are programs and run with the same rights as PULSE itself. Installing one is therefore
always confirmed on the TV, and only add-ons from people you trust should be installed.

    python -m pulseos.addons install my.pulseaddon     install from a terminal
    python -m pulseos.addons list | remove <id>
"""
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from urllib.parse import quote, urlparse

from . import __version__, core
from .player import player
from .core import DATA, ROOT, log

ADDONS = DATA / "addons"
DEV = ROOT / "addons"                       # unpacked add-ons for development: addons/<id>/
ID = re.compile(r"[a-z][a-z0-9_-]{1,39}")
CAPABILITIES = ("tv_dpad", "continue_watching", "direct_search", "direct_play",
                "player_info", "player_control")
MAX_PACKAGE = 60 * 1024 * 1024
MAX_UNPACKED = 150 * 1024 * 1024
MAX_FILES = 2000
ROUTE = re.compile(r"/[A-Za-z0-9._~/-]{0,120}")
SEARCH_TIMEOUT = 15                          # seconds an add-on may take to answer a search
# A requirement is a plain package name with optional version bounds: no URLs, paths, options or markers.
REQUIREMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,._-]+\])?\s*((==|>=|<=|~=|!=|<|>)\s*[A-Za-z0-9.*+!_-]+\s*,?\s*)*")

KEEP = re.compile(r"[A-Za-z0-9._-][A-Za-z0-9._ /-]{0,119}")
MAX_KEEP = 40
state = core.Store("addons", {"disabled": [], "notices": []})
loaded = {}                                  # id -> {"manifest", "tile", "prefix", "search", "error"}
_staged = {}                                 # token -> (path, manifest, expires)
_lock = threading.RLock()


class AddonError(Exception):
    """Something wrong with an add-on file, with a message fit for the TV."""


# ---------- manifest ----------

def prefix_of(addon_id):
    return f"/addon/{addon_id}"


def validate_manifest(raw, code_dir=None):
    if not isinstance(raw, dict):
        raise AddonError("manifest.json is not an object")
    addon_id = str(raw.get("id", ""))
    if not ID.fullmatch(addon_id):
        raise AddonError("The add-on id must be 2-40 lowercase letters, digits, - or _")
    if raw.get("mount_prefix", prefix_of(addon_id)).rstrip("/") != prefix_of(addon_id):
        raise AddonError(f"mount_prefix must be {prefix_of(addon_id)}")
    data_subdir = str(raw.get("data_subdir") or f"addons/{addon_id}").strip("/")
    if data_subdir != f"addons/{addon_id}":
        raise AddonError(f"data_subdir must be addons/{addon_id}")
    entry = str(raw.get("entrypoint") or "addon.py")
    parts = Path(entry).parts
    if Path(entry).is_absolute() or ".." in parts or not entry.endswith(".py"):
        raise AddonError("entrypoint must be a .py file inside the add-on")
    if code_dir is not None and not (Path(code_dir) / entry).is_file():
        raise AddonError(f"entrypoint {entry} is missing")
    caps = [str(c) for c in raw.get("capabilities", []) if isinstance(c, str)][:12]
    raw_routes = raw.get("routes") if isinstance(raw.get("routes"), dict) else {}
    routes = {}
    for key, value in raw_routes.items():
        if isinstance(key, str) and isinstance(value, str) and ROUTE.fullmatch(value) and ".." not in value:
            routes[key[:30]] = value
        elif key == "search":
            raise AddonError("routes.search must be a path such as /api/search")
    routes.setdefault("search", "/api/search")
    tile = raw.get("app_tile") if isinstance(raw.get("app_tile"), dict) else {}
    pulse = pulse_range(raw.get("pulse"))
    keep = keep_paths(raw.get("keep"))
    tv_ui = bool(raw.get("tv_ui", tile.get("tv_ui", False)))
    return {
        "id": addon_id, "name": str(raw.get("name") or addon_id)[:60], "version": str(raw.get("version") or "0")[:20],
        "description": str(raw.get("description") or "")[:300], "mount_prefix": prefix_of(addon_id),
        "data_subdir": data_subdir, "entrypoint": entry, "tv_ui": tv_ui, "capabilities": caps, "routes": routes,
        "pulse": pulse, "keep": keep,
        "app_tile": {"name": str(tile.get("name") or raw.get("name") or addon_id)[:40],
                     "category": str(tile.get("category") or "media")[:20], "tv_ui": tv_ui},
    }


def pulse_range(raw):
    """The PULSE versions an add-on was built for: {"min": "2.4.0", "max": "2.9"} (either may be left out)."""
    if raw in (None, {}):
        return {"min": "", "max": ""}
    if not isinstance(raw, dict):
        raise AddonError('"pulse" must look like {"min": "2.4.0", "max": "2.9.9"}')
    out = {}
    for key in ("min", "max"):
        value = str(raw.get(key) or "").strip()
        if value and not re.fullmatch(r"\d+(\.\d+){0,3}", value):
            raise AddonError(f'pulse.{key} must be a version such as 2.4.0')
        out[key] = value
    if out["min"] and out["max"] and version_key(out["min"]) > version_key(out["max"]):
        raise AddonError("pulse.min is higher than pulse.max")
    return out


def keep_paths(raw):
    """Files and folders inside the add-on's data folder that an update leaves alone (relative paths)."""
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise AddonError('"keep" must be a list of relative paths, for example ["config.json", "accounts/"]')
    out = []
    for item in raw[:MAX_KEEP]:
        raw_path = str(item).strip().replace("\\", "/")
        path = raw_path.strip("/")
        parts = Path(path).parts
        if raw_path.startswith("/") or not path or not KEEP.fullmatch(path) or ".." in parts or parts[0] == "code" or "." in parts:
            raise AddonError(f"Cannot keep “{str(item)[:40]}”: use a path inside the add-on's data folder, not code/")
        out.append(path)
    return out


def compatibility(manifest, version=None):
    """How this PULSE fits the add-on's declared range: ok, pulse_too_old (PULSE is older than min) or
    pulse_too_new (PULSE is newer than max). An add-on that declares no range is always ok."""
    current = version_key(version or __version__)
    low, high = manifest["pulse"]["min"], manifest["pulse"]["max"]
    status = "ok"
    if low and current < version_key(low):
        status = "pulse_too_old"
    elif high and current > version_key(high) and not _within(high, version or __version__):
        status = "pulse_too_new"
    return {"status": status, "pulse_version": version or __version__, "min": low, "max": high}


def _within(high, current):
    """A max of 2.9 covers every 2.9.x release."""
    given = version_key(high)
    return bool(given) and version_key(current)[:len(given)] == given and len(re.findall(r"\d+", high)) < 3


def version_key(version):
    """Comparable form of a version such as 1.0.1 (numbers only; 1.0 equals 1.0.0)."""
    numbers = [int(n) for n in re.findall(r"\d+", str(version))[:6]]
    while numbers and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


def installed_version(addon_id):
    """Version of the copy installed from a .pulseaddon file, or None."""
    try:
        raw = json.loads((ADDONS / addon_id / "code" / "manifest.json").read_text(encoding="utf-8"))
        return str(raw.get("version") or "0")[:20]
    except (OSError, ValueError, AttributeError):
        return None


def install_action(manifest):
    """What installing this manifest would do: install, update, same (already installed) or older."""
    current = installed_version(manifest["id"])
    if current is None:
        return "install", None
    new, old = version_key(manifest["version"]), version_key(current)
    return ("update" if new > old else "same" if new == old else "older"), current


def requirements_of(directory):
    """The add-on's requirement lines, refusing anything that is not a plain package specifier."""
    path = Path(directory) / "requirements.txt"
    if not path.is_file():
        return []
    lines = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if not REQUIREMENT.fullmatch(line):
            raise AddonError(f"Unsupported requirement “{line[:40]}”. Only plain package names with versions are allowed")
        lines.append(line)
    return lines


# ---------- packages ----------

def _safe_extract(package, target):
    """Unpack a ZIP without trusting its paths, links or sizes."""
    if package.stat().st_size > MAX_PACKAGE:
        raise AddonError("The add-on file is too large")
    try:
        archive = zipfile.ZipFile(package)
    except zipfile.BadZipFile:
        raise AddonError("This is not a valid .pulseaddon file")
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise AddonError("The add-on is too large when unpacked")
        root = Path(target).resolve()
        for info in infos:
            name = info.filename
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise AddonError("Links inside add-ons are not allowed")
            dest = (root / name).resolve()
            if name.startswith(("/", "\\")) or not dest.is_relative_to(root):
                raise AddonError("The add-on has unsafe file paths")
        archive.extractall(root)
    # Some archives hold everything in one top folder.
    if not (root / "manifest.json").is_file():
        sub = [d for d in root.iterdir() if d.is_dir() and (d / "manifest.json").is_file()]
        if len(sub) == 1:
            for item in sub[0].iterdir():
                shutil.move(str(item), str(root / item.name))
            sub[0].rmdir()
    if not (root / "manifest.json").is_file():
        raise AddonError("manifest.json is missing")
    try:
        return validate_manifest(json.loads((root / "manifest.json").read_text(encoding="utf-8")), root)
    except ValueError:
        raise AddonError("manifest.json is not valid JSON")


def inspect_package(path):
    """Describe an add-on file without installing it."""
    with tempfile.TemporaryDirectory(prefix="pulse-addon-") as tmp:
        manifest = _safe_extract(Path(path), tmp)
        action, current = install_action(manifest)
        return {"manifest": manifest, "requirements": requirements_of(tmp), "installed": manifest["id"] in installed_ids(),
                "action": action, "installed_version": current, "size": Path(path).stat().st_size,
                "compat": compatibility(manifest)}


def stage(path):
    """Remember an uploaded file until someone confirms it on the TV. Returns (token, description)."""
    description = inspect_package(path)
    token = os.urandom(12).hex()
    keep = DATA / "uploads" / f"addon-{token}.pulseaddon"
    shutil.copyfile(path, keep)
    os.chmod(keep, 0o600)
    with _lock:
        for old, (p, _, expires) in list(_staged.items()):
            if expires < _now():
                Path(p).unlink(missing_ok=True)
                _staged.pop(old, None)
        _staged[token] = (str(keep), description["manifest"], _now() + 900)
    return token, description


def _now():
    import time
    return time.time()


def staged(token):
    with _lock:
        entry = _staged.get(token)
    return entry if entry and entry[2] > _now() else None


def install(path, run_pip=True):
    """Unpack an add-on into the data folder, install its requirements, and record it. Needs a restart to load.

    A newer version of an installed add-on replaces it: the old code and the add-on's saved data are deleted and a
    fresh copy is installed, except the files and folders the new manifest lists under "keep", which stay exactly as
    they were (so the add-on does not need to be set up again). The same or an older version is refused. An add-on
    that needs a newer PULSE than this one is refused; one built for an older PULSE is installed with a warning."""
    with _lock, tempfile.TemporaryDirectory(prefix="pulse-addon-") as tmp:
        manifest = _safe_extract(Path(path), tmp)
        addon_id = manifest["id"]
        action, current = install_action(manifest)
        if action == "same":
            raise AddonError(f"{manifest['name']} {manifest['version']} is already installed")
        if action == "older":
            raise AddonError(f"A newer version of {manifest['name']} ({current}) is already installed")
        fit = compatibility(manifest)
        if fit["status"] == "pulse_too_old":
            raise AddonError(f"{manifest['name']} needs PULSE {fit['min']} or newer. This TV box has {fit['pulse_version']}: update PULSE first")
        wanted = requirements_of(tmp)
        if wanted and run_pip:
            req = Path(tmp) / "requirements.txt"
            before = _installed_packages([_package_name(r) for r in wanted])
            code, _, err = core.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--quiet",
                                     "--only-binary", ":all:", "-r", str(req)], timeout=900)
            if code != 0:
                raise AddonError("Could not install the add-on's requirements: " + (err.strip().splitlines() or ["pip failed"])[-1][:120])
        else:
            before = None
        base = ADDONS / addon_id
        kept = Path(tmp).with_name(Path(tmp).name + "-keep")
        if action == "update":
            _stash_kept(base, manifest["keep"], kept)
            owned = _read_owned(base)
            shutil.rmtree(base, ignore_errors=True)       # a fresh copy: only the "keep" paths survive
        else:
            owned = []
        base.mkdir(parents=True, exist_ok=True)
        if action == "update":
            _restore_kept(kept, base)
        if before is not None:
            owned = sorted(set(owned) | (set(_installed_packages([_package_name(r) for r in wanted])) - set(before)))
        if owned:
            core.write_atomic(base / OWNED, json.dumps(owned))
        new, old = base / "code.new", base / "code"
        shutil.rmtree(new, ignore_errors=True)
        shutil.copytree(tmp, new)
        shutil.rmtree(old, ignore_errors=True)
        os.replace(new, old)
        state.edit(lambda d: d.update(disabled=[x for x in d["disabled"] if x != addon_id],
                                      notices=[n for n in d.get("notices", []) if n.get("id") != addon_id][-9:]
                                      + [{"id": addon_id, "name": manifest["name"], "version": manifest["version"], "action": action}]))
    if action == "update":
        log.info("updated add-on %s from %s to %s (kept: %s)", addon_id, current, manifest["version"], manifest["keep"] or "nothing")
    else:
        log.info("installed add-on %s %s", addon_id, manifest["version"])
    return {**manifest, "action": action, "previous_version": current, "compat": fit}


OWNED = "pip-owned.json"          # Python packages that installing this add-on added (so removing it can take them out)


def _package_name(requirement):
    return re.split(r"[\[<>=!~;\s]", requirement, 1)[0].lower().replace("_", "-")


def _installed_packages(names):
    import importlib.metadata as md
    found = []
    for n in names:
        try:
            md.version(n)
            found.append(n)
        except md.PackageNotFoundError:
            pass
    return found


def _read_owned(base):
    try:
        return [str(n) for n in json.loads((Path(base) / OWNED).read_text())]
    except (OSError, ValueError, TypeError):
        return []


def _stash_kept(base, keep, stash):
    """Copy the "keep" paths out of the old data folder before it is replaced."""
    shutil.rmtree(stash, ignore_errors=True)
    root = Path(base).resolve()
    for rel in keep:
        src = (root / rel).resolve()
        if not src.is_relative_to(root) or not src.exists() or src.is_symlink():
            continue
        dest = stash / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dest, symlinks=False) if src.is_dir() else shutil.copy2(src, dest)


def _restore_kept(stash, base):
    if Path(stash).is_dir():
        shutil.copytree(stash, base, dirs_exist_ok=True)
        shutil.rmtree(stash, ignore_errors=True)


def remove(addon_id):
    """Take an add-on out completely: its code, everything it saved, its tile, its Continue Watching items,
    its remote-button mappings, its waiting files and the Python packages only it needed."""
    player.clear(addon_id)
    if not ID.fullmatch(addon_id):
        raise AddonError("Unknown add-on")
    base = ADDONS / addon_id
    owned = _read_owned(base)
    with _lock:
        shutil.rmtree(base, ignore_errors=True)
        loaded.pop(addon_id, None)
        state.edit(lambda d: d.update(disabled=[x for x in d["disabled"] if x != addon_id],
                                      notices=[n for n in d.get("notices", []) if n.get("id") != addon_id]))
        for token, (path, manifest, _) in list(_staged.items()):
            if manifest.get("id") == addon_id:
                Path(path).unlink(missing_ok=True)
                _staged.pop(token, None)
    core.apps_store.edit(lambda apps: apps.__setitem__(slice(None), [a for a in apps if a.get("addon") != addon_id]))
    core.purge_app(addon_id)
    _drop_packages(owned)
    log.info("removed add-on %s completely", addon_id)


def _drop_packages(owned):
    """pip uninstall the packages an add-on added, unless PULSE or another add-on also needs them."""
    if not owned:
        return
    needed = set()
    files = [ROOT / "requirements.txt", ROOT / "requirements-voice.txt"]
    for _, code, data_dir, _o in sources():
        files.append(code / "requirements.txt")
        needed.update(_read_owned(data_dir))
    for f in files:
        try:
            needed.update(_package_name(l.split("#", 1)[0].strip()) for l in f.read_text().splitlines() if l.split("#", 1)[0].strip())
        except OSError:
            pass
    drop = [n for n in owned if n not in needed and re.fullmatch(r"[a-z0-9][a-z0-9.-]*", n)]
    if drop:
        core.run([sys.executable, "-m", "pip", "uninstall", "-y", "--quiet", *drop], timeout=300)


def notices():
    """Installs and updates that have not been shown yet as a confirmation on the TV."""
    return state.get().get("notices", [])


def clear_notices():
    state.edit(lambda d: d.update(notices=[]))


def set_enabled(addon_id, on):
    state.edit(lambda d: d.update(disabled=[x for x in d["disabled"] if x != addon_id] + ([] if on else [addon_id])))


def sources():
    """(id, code_dir, data_dir, origin) for every add-on on disk."""
    found = {}
    for origin, base in (("installed", ADDONS), ("development", DEV)):
        if base.is_dir():
            for d in sorted(base.iterdir()):
                code = d / "code" if origin == "installed" else d
                if ID.fullmatch(d.name) and (code / "manifest.json").is_file():
                    found.setdefault(d.name, (d.name, code, ADDONS / d.name, origin))
    return list(found.values())


def installed_ids():
    return {s[0] for s in sources()}


def listing():
    out = []
    for addon_id, code, _, origin in sources():
        try:
            manifest = validate_manifest(json.loads((code / "manifest.json").read_text(encoding="utf-8")), code)
            error = ""
        except (AddonError, ValueError, OSError) as e:
            manifest, error = {"id": addon_id, "name": addon_id, "version": "?", "description": "", "capabilities": []}, str(e)
        fit = compatibility(manifest) if manifest.get("pulse") else {"status": "ok", "min": "", "max": ""}
        out.append({**{k: manifest.get(k) for k in ("id", "name", "version", "description", "capabilities")},
                    "origin": origin, "compat": fit, "enabled": addon_id not in state.get()["disabled"],
                    "running": addon_id in loaded and not loaded[addon_id].get("error"),
                    "error": error or loaded.get(addon_id, {}).get("error", "")})
    return out


# ---------- loading ----------

class AddonCore:
    """What an add-on may use of PULSE: a few facts and the Continue Watching bridge, tied to its own id."""

    def __init__(self, addon_id):
        self._id = addon_id
        self.PORT = core.PORT
        self.HOME_URL = core.HOME_URL
        self.DATA = core.DATA
        self.PULSE_NAME = "PULSE TV Launcher"
        self.PULSE_VERSION = __version__

    @property
    def pulse_version(self):
        """The PULSE version that is running, such as "2.5.0"."""
        return __version__

    def compatibility(self):
        """{"status": "ok" | "pulse_too_old" | "pulse_too_new", "pulse_version", "min", "max"}: how this PULSE fits the range
        the add-on declared in manifest.json ("pulse": {"min", "max"}). Use it to warn or to fall back."""
        manifest = loaded.get(self._id, {}).get("manifest")
        return compatibility(manifest) if manifest else {"status": "ok", "pulse_version": __version__, "min": "", "max": ""}

    def is_compatible(self, minimum="", maximum=""):
        """True if the running PULSE is at least `minimum` and at most `maximum` (either may be left empty)."""
        return compatibility({"pulse": {"min": minimum or "", "max": maximum or ""}})["status"] == "ok"

    def program_hash(self):
        """SHA-256 of PULSE's own program files (pulseos/*.py). Compare it with the value published for the release to
        check that this PULSE is the genuine one. It cannot prove anything to code already running inside PULSE, so
        treat it as a sanity check, not a security boundary."""
        import hashlib
        h = hashlib.sha256()
        for path in sorted((ROOT / "pulseos").glob("*.py")):
            h.update(path.name.encode() + b"\0" + path.read_bytes())
        return h.hexdigest()

    def report_addon_watch(self, addon_id, item):
        if addon_id != self._id:
            raise ValueError("an add-on may only report its own items")
        core.report_addon_watch(addon_id, item)

    def report_player(self, info):
        """What this add-on is playing now, for the phone remote. Call it every few seconds while playing."""
        player.report(self._id, info)

    def clear_player(self):
        player.clear(self._id)

    def toast(self, text):
        from . import actions
        actions.toast(str(text)[:200], title=loaded.get(self._id, {}).get("manifest", {}).get("name", "Add-on"))


def _import(addon_id, code, entry):
    name = f"pulse_addon_{addon_id.replace('-', '_')}"
    before = set(sys.modules)
    sys.path.insert(0, str(code))
    try:
        spec = importlib.util.spec_from_file_location(name, code / entry)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    finally:
        # Plain names such as "blueprint" must not leak to the next add-on that has a file of the same name.
        for added in set(sys.modules) - before:
            file = getattr(sys.modules.get(added), "__file__", "") or ""
            if added != name and file and Path(file).resolve().is_relative_to(Path(code).resolve()):
                sys.modules.pop(added, None)
    return module


def _tile(manifest, result):
    prefix = manifest["mount_prefix"]
    given = result.get("app_tile") if isinstance(result, dict) and isinstance(result.get("app_tile"), dict) else {}
    icon = str(given.get("icon") or f"{prefix}/static/icon.svg")
    if not icon.startswith((prefix + "/", "/static/")):
        icon = ""
    return {"id": manifest["id"], "name": manifest["app_tile"]["name"], "url": f"http://127.0.0.1:{core.PORT}{prefix}/",
            "icon": icon, "color": "#1b1b1f", "category": manifest["app_tile"]["category"], "tv_ui": manifest["tv_ui"],
            "addon": manifest["id"], "builtin": False}


def _add_tile(tile):
    def fn(apps):
        for i, existing in enumerate(apps):
            if existing["id"] == tile["id"]:
                if existing.get("addon") != tile["id"]:
                    raise AddonError("An app with this id already exists")
                apps[i] = {**existing, **tile}
                return
        apps.append(tile)
    core.apps_store.edit(fn)


def load_one(app, addon_id, code, data_dir):
    manifest = validate_manifest(json.loads((code / "manifest.json").read_text(encoding="utf-8")), code)
    if manifest["id"] != addon_id:
        raise AddonError("The folder name and the add-on id differ")
    data_dir.mkdir(parents=True, exist_ok=True)
    module = _import(addon_id, code, manifest["entrypoint"])
    kwargs = {"core": AddonCore(addon_id), "data_dir": data_dir, "url_prefix": manifest["mount_prefix"]}
    if hasattr(module, "register"):
        result = module.register(app, **kwargs)
    elif hasattr(module, "register_addon"):
        result = module.register_addon({"app": app, **kwargs})
    else:
        raise AddonError("The entry point has no register() function")
    if not any(rule.rule.startswith(manifest["mount_prefix"] + "/") or rule.rule == manifest["mount_prefix"]
               for rule in app.url_map.iter_rules()):
        raise AddonError("The add-on did not mount anything under its prefix")
    tile = _tile(manifest, result)
    _add_tile(tile)
    hook = result.get("search") if isinstance(result, dict) and callable(result.get("search")) else None
    player.register(addon_id, manifest["mount_prefix"], result.get("control") if isinstance(result, dict) else None)
    loaded[addon_id] = {"manifest": manifest, "tile": tile, "prefix": manifest["mount_prefix"], "search": hook, "error": ""}
    log.info("add-on %s %s mounted at %s", addon_id, manifest["version"], manifest["mount_prefix"])


def load_all(app):
    """Mount every enabled add-on. A broken add-on is reported and skipped; it never stops PULSE."""
    disabled = set(state.get()["disabled"])
    for addon_id, code, data_dir, _ in sources():
        if addon_id in disabled:
            continue
        try:
            load_one(app, addon_id, code, data_dir)
        except Exception as e:
            log.exception("add-on %s failed to load", addon_id)
            loaded[addon_id] = {"manifest": {}, "error": str(e) if isinstance(e, AddonError) else f"{type(e).__name__}: {e}"[:160]}
    return loaded


# ---------- addresses and direct search / play ----------

def with_capability(capability):
    return [i for i in loaded.values() if not i.get("error") and capability in i["manifest"].get("capabilities", [])]


def addon_of_url(url):
    """The add-on id if the URL is one of PULSE's own add-on pages, else None."""
    u = urlparse(url or "")
    if u.hostname not in ("127.0.0.1", "localhost") or u.port != core.PORT:
        return None
    m = re.match(r"/addon/([a-z][a-z0-9_-]{1,39})(?:/|$)", u.path)
    return m.group(1) if m else None


def tv_ui_url(url):
    """True for pages of add-ons that draw their own D-pad interface (keys pass straight through)."""
    addon_id = addon_of_url(url)
    info = loaded.get(addon_id) if addon_id else None
    return bool(info and not info.get("error") and info["manifest"].get("tv_ui"))


def build_url(addon_id, *, search=None, play=None, play_query=None, catalog=None, episode=None):
    """Address that opens an add-on straight into a search, or into playback by id or by title."""
    if not ID.fullmatch(str(addon_id)):
        return None
    query = []
    if search is not None:
        query.append(("search", search))
    elif play is not None:
        query.append(("play", play))
        if episode:
            query.append(("ep", episode))
    elif play_query is not None:
        query.append(("play_query", play_query))
    if catalog and (search is not None or play is not None or play_query is not None):
        query.append(("catalog", catalog))
    tail = "&".join(f"{k}={quote(str(v), safe='')}" for k, v in query)
    return f"http://127.0.0.1:{core.PORT}{prefix_of(addon_id)}/" + (f"?{tail}" if tail else "")


_search_pool = ThreadPoolExecutor(4, thread_name_prefix="addon-search")


def _own_url(addon_id, url):
    """An address of this add-on's own pages, made absolute; anything else (another site) is refused."""
    if not isinstance(url, str) or not url:
        return None
    prefix = prefix_of(addon_id)
    if url == prefix or url.startswith(prefix + "/") or url.startswith(prefix + "?"):
        return f"http://127.0.0.1:{core.PORT}{url}"
    return url if addon_of_url(url) == addon_id else None


def _image(addon_id, url):
    if not isinstance(url, str) or not url:
        return ""
    if url.startswith(("https://", "http://")):
        return url[:500]
    return url[:500] if url.startswith(prefix_of(addon_id) + "/") else ""


def normalize_result(addon_id, name, item):
    """One search result in the shape the Search screen shows, or None if it cannot be played."""
    if not isinstance(item, dict):
        return None
    rid = str(item.get("id") or "")[:200]
    title = str(item.get("title") or item.get("name") or "").strip()[:200]
    if not title:
        return None
    catalog = str(item.get("catalog") or "")[:60]
    url = (_own_url(addon_id, item.get("url")) or _own_url(addon_id, item.get("play_url"))
           or (build_url(addon_id, play=rid, catalog=catalog or None) if rid else None))
    if not url:
        return None
    return {"id": rid or title, "addon_id": addon_id, "addon_name": name, "title": title,
            "type": "series" if str(item.get("type") or "").lower() in ("series", "tv", "show") else "movie",
            "catalog": catalog, "provider": str(item.get("provider") or "")[:60], "year": str(item.get("year") or "")[:10],
            "rating": str(item.get("rating") or "")[:10],
            "overview": str(item.get("desc") or item.get("overview") or item.get("description") or "")[:600],
            "poster": _image(addon_id, item.get("poster")), "backdrop": _image(addon_id, item.get("backdrop")),
            "url": url, "links": [{"app": addon_id, "label": f"Play on {name}", "available": True, "url": url}]}


def _ask(info, query, catalog, app):
    """(HTTP status, JSON) from the add-on's search hook, else from its mounted search route."""
    base_url = f"http://127.0.0.1:{core.PORT}"
    if info.get("search"):
        return 200, info["search"](query, catalog=catalog, base_url=base_url)
    if app is None:
        raise AddonError("No web app to ask")
    params = {"q": query, **({"catalog": catalog} if catalog else {})}
    route = info["prefix"] + info["manifest"]["routes"]["search"]
    client = app.test_client()
    resp = client.get(route, query_string=params, base_url=base_url, environ_base={"REMOTE_ADDR": "127.0.0.1"})
    return resp.status_code, resp.get_json(silent=True)


def search_addon(addon_id, query, catalog=None, app=None, limit=24):
    """Search inside an add-on with the direct_search capability (contract: docs/ADDONS.md, "Search").
    Raises AddonError if it cannot be searched; otherwise returns ok/results, or auth_required with auth_url."""
    info = loaded.get(addon_id)
    if not info or info.get("error") or "direct_search" not in info["manifest"].get("capabilities", []):
        raise AddonError("This add-on cannot be searched")
    name = info["manifest"]["name"]
    query = str(query or "").strip()[:120]
    catalog = str(catalog).strip()[:60] if catalog else None
    out = {"ok": True, "addon_id": addon_id, "addon_name": name, "query": query, "results": [],
           "search_url": build_url(addon_id, search=query) if query else build_url(addon_id)}
    if not query:
        return out
    try:
        status, data = _search_pool.submit(_ask, info, query, catalog, app).result(timeout=SEARCH_TIMEOUT)
    except FutureTimeout:
        return {**out, "ok": False, "error": f"{name} took too long to answer"}
    except Exception as e:
        log.warning("search in add-on %s failed: %s", addon_id, f"{type(e).__name__}: {e}"[:200])
        return {**out, "ok": False, "error": f"{name} could not search"}
    data = data if isinstance(data, dict) else {}
    if status == 401 or data.get("auth_required") is True:
        return {**out, "ok": False, "auth_required": True,
                "error": str(data.get("error") or f"{name} needs you to sign in")[:200],
                "auth_url": _own_url(addon_id, data.get("auth_url")) or build_url(addon_id)}
    if status >= 400 or data.get("ok") is False:
        return {**out, "ok": False, "error": str(data.get("error") or f"{name} could not search")[:200]}
    items = data.get("results") if isinstance(data.get("results"), list) else []
    results = [r for r in (normalize_result(addon_id, name, i) for i in items[:200]) if r]
    return {**out, "results": results[:max(1, int(limit))]}


def searchable(visible_ids=None):
    """Loaded add-ons that can be searched, optionally only those whose tile the profile shows."""
    out = []
    for info in with_capability("direct_search"):
        m = info["manifest"]
        if visible_ids is None or m["id"] in visible_ids:
            out.append({"id": m["id"], "name": info["tile"]["name"], "icon": info["tile"].get("icon", "")})
    return out


def _names(capability):
    return {n.lower(): i["manifest"]["id"] for i in with_capability(capability)
            for n in {i["manifest"]["id"], i["manifest"]["name"], i["tile"]["name"]}}


def voice_command(agent, command):
    """Claim "search for X in <add-on>" and "play X in <add-on>" for installed add-ons. None passes to the agent."""
    from . import actions
    searchable, playable = _names("direct_search"), _names("direct_play")
    if not searchable and not playable:
        return None

    def pattern(names):
        return "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    if searchable:
        m = re.fullmatch(r"(?:search|find|look up)(?: for)? (.+?) (?:in|on|inside|using) (?:the )?(" + pattern(searchable) + r")(?: app)?", command) \
            or re.fullmatch(r"(?:open )(" + pattern(searchable) + r") (?:and )?(?:search|find)(?: for)? (.+)", command)
        if m:
            query, name = (m.group(1), m.group(2)) if m.re.pattern.startswith("(?:search") else (m.group(2), m.group(1))
            actions.addon_search(searchable[name.lower()], query)
            return f"Searching {name} for {query}."
    if playable:
        m = re.fullmatch(r"(?:play|watch|put on) (.+?) (?:in|on|inside|using) (?:the )?(" + pattern(playable) + r")(?: app)?", command)
        if m:
            actions.addon_play(playable[m.group(2).lower()], m.group(1), by_title=True)
            return f"Playing {m.group(1)} in {m.group(2)}."
    return None


def agent_tools():
    searchable = [i["manifest"]["id"] for i in with_capability("direct_search")]
    playable = [i["manifest"]["id"] for i in with_capability("direct_play")]
    tools = []
    string = lambda d, **kw: {"type": "string", "description": d, **kw}
    if searchable:
        tools.append({"type": "function", "function": {
            "name": "addon_search", "description": "Search inside an installed add-on app.",
            "parameters": {"type": "object", "properties": {"addon": string("add-on id", enum=searchable), "query": string("what to search"),
                                                           "catalog": string("catalog name if the user asked for one")},
                           "required": ["addon", "query"]}}})
    if playable:
        tools.append({"type": "function", "function": {
            "name": "addon_play", "description": "Play a title inside an installed add-on app.",
            "parameters": {"type": "object", "properties": {"addon": string("add-on id", enum=playable), "title": string("title to play"),
                                                           "catalog": string("catalog name if the user asked for one")},
                           "required": ["addon", "title"]}}})
    return tools


def run_tool(name, args):
    from . import actions
    addon_id = str(args.get("addon", ""))
    info = loaded.get(addon_id)
    if not info or info.get("error"):
        return "That add-on is not installed."
    if name == "addon_search":
        return "Searching." if actions.addon_search(addon_id, str(args["query"])[:120], args.get("catalog")) else "I could not open it."
    return "Playing." if actions.addon_play(addon_id, str(args["title"])[:120], args.get("catalog"), by_title=True) else "I could not open it."


# ---------- command line ----------

def main(argv):
    command = argv[0] if argv else "list"
    if command == "list":
        for a in listing():
            print(f"{a['id']:20} {a['version']:8} {'on ' if a['enabled'] else 'off'} {a['name']}  {a['error']}")
    elif command == "remove" and len(argv) == 2:
        remove(argv[1])
        print("removed (restart PULSE)")
    elif command == "install" and len(argv) >= 2:
        info = inspect_package(argv[1])
        m = info["manifest"]
        if info["action"] in ("same", "older"):
            print(f"{m['name']} {info['installed_version']} is already installed; this file is {m['version']}.")
            return 1
        if info["action"] == "update":
            keep = m["keep"]
            print(f"Update from {info['installed_version']}: the old version and its saved data are deleted"
                  + (f", except {', '.join(keep)}." if keep else "."))
        if info["compat"]["status"] != "ok":
            print(f"Warning: built for PULSE {info['compat']['min'] or '?'} to {info['compat']['max'] or 'any'}; this is {info['compat']['pulse_version']}.")
        print(f"{m['name']} {m['version']} (id {m['id']})\n{m['description']}\ncapabilities: {', '.join(m['capabilities']) or 'none'}"
              f"\npython packages: {', '.join(info['requirements']) or 'none'}\n\nAn add-on is a program that runs with PULSE's rights.")
        if "--yes" not in argv and input("Install it? [y/N] ").strip().lower() != "y":
            return 1
        install(argv[1])
        print("installed. Restart PULSE to load it.")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except AddonError as e:
        print("Error:", e)
        sys.exit(1)
