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
from pathlib import Path
from urllib.parse import quote, urlparse

from . import core
from .core import DATA, ROOT, log

ADDONS = DATA / "addons"
DEV = ROOT / "addons"                       # unpacked add-ons for development: addons/<id>/
ID = re.compile(r"[a-z][a-z0-9_-]{1,39}")
CAPABILITIES = ("tv_dpad", "continue_watching", "direct_search", "direct_play")
MAX_PACKAGE = 60 * 1024 * 1024
MAX_UNPACKED = 150 * 1024 * 1024
MAX_FILES = 2000
# A requirement is a plain package name with optional version bounds: no URLs, paths, options or markers.
REQUIREMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,._-]+\])?\s*((==|>=|<=|~=|!=|<|>)\s*[A-Za-z0-9.*+!_-]+\s*,?\s*)*")

state = core.Store("addons", {"disabled": []})
loaded = {}                                  # id -> {"manifest", "tile", "prefix", "error"}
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
    tile = raw.get("app_tile") if isinstance(raw.get("app_tile"), dict) else {}
    tv_ui = bool(raw.get("tv_ui", tile.get("tv_ui", False)))
    return {
        "id": addon_id, "name": str(raw.get("name") or addon_id)[:60], "version": str(raw.get("version") or "0")[:20],
        "description": str(raw.get("description") or "")[:300], "mount_prefix": prefix_of(addon_id),
        "data_subdir": data_subdir, "entrypoint": entry, "tv_ui": tv_ui, "capabilities": caps,
        "app_tile": {"name": str(tile.get("name") or raw.get("name") or addon_id)[:40],
                     "category": str(tile.get("category") or "media")[:20], "tv_ui": tv_ui},
    }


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
        return {"manifest": manifest, "requirements": requirements_of(tmp),
                "installed": manifest["id"] in installed_ids(), "size": Path(path).stat().st_size}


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
    """Unpack an add-on into the data folder, install its requirements, and record it. Needs a restart to load."""
    with _lock, tempfile.TemporaryDirectory(prefix="pulse-addon-") as tmp:
        manifest = _safe_extract(Path(path), tmp)
        addon_id = manifest["id"]
        wanted = requirements_of(tmp)
        if wanted and run_pip:
            req = Path(tmp) / "requirements.txt"
            code, _, err = core.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--quiet",
                                     "--only-binary", ":all:", "-r", str(req)], timeout=900)
            if code != 0:
                raise AddonError("Could not install the add-on's requirements: " + (err.strip().splitlines() or ["pip failed"])[-1][:120])
        base = ADDONS / addon_id
        base.mkdir(parents=True, exist_ok=True)
        new, old = base / "code.new", base / "code"
        shutil.rmtree(new, ignore_errors=True)
        shutil.copytree(tmp, new)
        shutil.rmtree(old, ignore_errors=True)
        os.replace(new, old)
        state.edit(lambda d: d.update(disabled=[x for x in d["disabled"] if x != addon_id]))
    log.info("installed add-on %s %s", addon_id, manifest["version"])
    return manifest


def remove(addon_id):
    if not ID.fullmatch(addon_id):
        raise AddonError("Unknown add-on")
    shutil.rmtree(ADDONS / addon_id / "code", ignore_errors=True)
    core.apps_store.edit(lambda apps: apps.__setitem__(slice(None), [a for a in apps if a.get("addon") != addon_id]))
    core.events.push("apps")
    loaded.pop(addon_id, None)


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
        out.append({**{k: manifest.get(k) for k in ("id", "name", "version", "description", "capabilities")},
                    "origin": origin, "enabled": addon_id not in state.get()["disabled"],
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

    def report_addon_watch(self, addon_id, item):
        if addon_id != self._id:
            raise ValueError("an add-on may only report its own items")
        core.report_addon_watch(addon_id, item)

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
    loaded[addon_id] = {"manifest": manifest, "tile": tile, "prefix": manifest["mount_prefix"], "error": ""}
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
