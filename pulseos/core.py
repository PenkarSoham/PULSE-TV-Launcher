# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Paths, crash-safe JSON storage, settings, apps, profiles and the event bus."""
import copy
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("PULSE_DATA", Path.home() / ".local/share/pulse")).expanduser()
WEB = ROOT / "web"
STATIC = ROOT / "static"
REMOTE = ROOT / "remote" / "www"
PORT = int(os.environ.get("PULSE_PORT", "5000"))
HOME_URL = f"http://127.0.0.1:{PORT}/"

for _d in (DATA, DATA / "uploads", DATA / "wallpapers", DATA / "icons", DATA / "cache", DATA / "ambient", DATA / "casts"):
    _d.mkdir(parents=True, exist_ok=True)
os.chmod(DATA, 0o700)

log = logging.getLogger("pulse")


def run(cmd, timeout=15, env=None, input_text=None):
    """Run an argv list (never a shell). Returns (returncode, stdout, stderr)."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env=env, input=input_text, errors="replace")
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", f"{cmd[0]}: not installed"
    except subprocess.TimeoutExpired:
        return 124, "", f"{cmd[0]}: timed out"


def which(name):
    return shutil.which(name)


def gui_env():
    env = os.environ.copy()
    env.setdefault("DISPLAY", ":0")
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    return env


def spawn(target, *args, name=None):
    """Start a daemon thread that logs instead of dying silently."""
    def wrapper():
        try:
            target(*args)
        except Exception:
            log.exception("thread %s crashed", name or target.__name__)
    t = threading.Thread(target=wrapper, daemon=True, name=name or target.__name__)
    t.start()
    return t


def write_atomic(path, text, mode=0o600):
    """Write so that a power cut leaves either the old file or the new one."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    dfd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


class Store:
    """A JSON document on disk with defaults and a .bak copy for corruption recovery."""

    def __init__(self, name, default):
        self.path = DATA / f"{name}.json"
        self.bak = DATA / f"{name}.json.bak"
        self.default = default
        self.lock = threading.RLock()
        self.recovered = False
        self.data = self._load()

    def _load(self):
        for path in (self.path, self.bak):
            if not path.exists():
                continue
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
                if type(value) is not type(self.default):
                    raise ValueError("unexpected type")
                if path == self.bak:
                    self.recovered = True
                    log.warning("recovered %s from backup", self.path.name)
                return self._merge(value)
            except (ValueError, OSError) as e:
                self.recovered = True
                log.warning("cannot read %s: %s", path, e)
        return copy.deepcopy(self.default)

    def _merge(self, value):
        if isinstance(self.default, dict):
            merged = copy.deepcopy(self.default)
            for key, val in value.items():
                base = merged.get(key)
                # Settings groups such as "agent" gain new keys over time; fill them in.
                if isinstance(val, dict) and isinstance(base, dict) and base:
                    merged[key] = {**base, **val}
                else:
                    merged[key] = val
            return merged
        return value

    def get(self):
        with self.lock:
            return copy.deepcopy(self.data)

    def save(self):
        with self.lock:
            if self.path.exists():
                try:
                    old = self.path.read_text(encoding="utf-8")
                    json.loads(old)
                    write_atomic(self.bak, old)
                except (ValueError, OSError):
                    pass
            write_atomic(self.path, json.dumps(self.data, indent=2, ensure_ascii=False))

    def update(self, patch):
        with self.lock:
            self.data.update(patch)
            self.save()
            return copy.deepcopy(self.data)

    def edit(self, fn):
        with self.lock:
            result = fn(self.data)
            self.save()
            return result


DEFAULT_SETTINGS = {
    "setup_done": False,
    "language": "en",
    "seen_version": "",             # last PULSE version whose "updated" popup was shown
    "appearance": "scenes",            # scenes | classic
    "scene": "night",
    "scene_cycle": False,
    "clock_style": "duo",              # duo | rounded | tall
    "clock_size": "big",               # big | small
    "clock_align": "auto",             # auto | left | center | right
    "greeting": True,
    "dock_scale": 100,                 # 50-150
    "dock_rows": 1,                    # 1-3
    "ui_sounds": True,
    "search_button": True,
    "navigation_mode": "spatial",      # spatial | air_mouse
    "air_speed": 40,
    "show_pointer": False,             # show the mouse pointer on the TV while PULSE is on
    "repeat_delay": 350,
    "repeat_interval": 90,
    "volume_mode": "standard",         # standard | slow | single
    "button_map": {},
    "weather_provider": "open-meteo",  # open-meteo | met-norway | wttr
    "location": {"name": "Mumbai", "lat": 19.076, "lon": 72.877, "country": "IN"},
    "units": "metric",
    "region": "IN",
    "prayer_method": 1,
    "football_leagues": ["eng.1", "esp.1", "uefa.champions", "ind.1"],
    "football_teams": "",
    "news_country": "IN",
    "widgets": ["weather", "top", "popular", "news", "cricket", "football", "prayer"],
    "wallpaper": {"mode": "scene", "files": [], "folder": "", "subreddits": ["wallpapers", "EarthPorn"], "interval": 10},
    "screensaver": True,
    "idle_minutes": 5,
    "caffeine": False,
    "screen_off_minutes": 30,
    "dnd": False,
    "panel_background": "blur",        # blur | clear
    "power_action": "menu",            # menu | screen_off | tv_off | sleep
    "inputs": {},                      # phys address -> {"name": str, "hidden": bool}
    "cec_turn_on_tv": True,
    "update_check": True,
    "integrity_check": True,          # check the system on the next start after a failed (unclean) shutdown
    "update_channel": "releases",     # releases (stable) | debug-releases (also pre-releases)
    "update_snooze_until": 0,
    "agent": {"speak": True, "wake_word": False, "voice": "en-IN-PrabhatNeural",
              "voice_engine": "natural",   # natural (offline Piper) | online (Microsoft)
              "voice_gender": "male",      # male | female (natural voices)
              "captions": True,            # show the reply at the bottom of the screen
              "effects": True,             # edge light while listening, thinking and speaking
              "effect_size": 40,           # its thickness in pixels on a 1080p screen (about 2 cm on a 43-inch TV)
              "model": "openai/gpt-oss-20b", "vision_model": "", "stt_model": "whisper-large-v3-turbo"},
    "ambient": {"style": "dynamic", "interval": 20},   # dynamic | wallpapers | scenes | aurora
    "ambilight": {"enabled": False,     # LED strip behind the TV following the picture (see docs/AMBILIGHT.md)
                  "output": "wled", "host": "wled.local", "port": 0,   # 0 = the usual port
                  "source": "screen", "video_device": "/dev/video0", "listen_port": 19446,
                  "leds_top": 49, "leds_right": 25, "leds_bottom": 49, "leds_left": 25,
                  "start": "top_left", "direction": "cw", "bottom_gap": 0, "color_order": "rgb",
                  "depth": 10, "black_bars": True, "brightness": 100, "saturation": 120,
                  "gamma": 22, "smooth": "medium", "fps": 25},   # gamma is stored times ten
}

DEFAULT_APPS = [
    {"id": "youtube", "name": "YouTube", "url": "https://www.youtube.com/tv#/", "icon": "/static/icons/youtube.svg", "color": "#1b1b1f", "ua": "tv", "builtin": True},
    {"id": "prime", "name": "Prime Video", "url": "https://www.primevideo.com/", "icon": "/static/icons/prime.svg", "color": "#0f171e", "builtin": True},
    {"id": "netflix", "name": "Netflix", "url": "https://www.netflix.com/browse", "icon": "/static/icons/netflix.svg", "color": "#000000", "builtin": True},
    {"id": "google", "name": "Google", "url": "https://www.google.com/", "icon": "/static/icons/google.svg", "color": "#202124", "builtin": True},
    {"id": "zee5", "name": "ZEE5", "url": "https://www.zee5.com/", "icon": "/static/icons/zee5.svg", "color": "#1a0b2e", "builtin": True},
    {"id": "sonyliv", "name": "Sony LIV", "url": "https://www.sonyliv.com/", "icon": "/static/icons/sonyliv.png", "color": "#111111", "builtin": True},
    {"id": "zoom", "name": "Zoom", "url": "https://zoom.us/join", "icon": "/static/icons/zoom.png", "color": "#0b5cff", "builtin": True},
]


def default_profile(name="Home", color="#4f8cff"):
    return {"id": uuid.uuid4().hex[:8], "name": name, "color": color, "order": [],
            "hidden": [], "other": [], "names": {}, "icons": {}, "continue": [], "recents": []}


settings = Store("settings", DEFAULT_SETTINGS)
apps_store = Store("apps", DEFAULT_APPS)
_first = default_profile()
profiles = Store("profiles", {"active": _first["id"], "profiles": [_first]})
secrets_store = Store("secrets", {"local_token": "", "devices": {}, "groq_key": "", "tmdb_key": "", "youtube_key": "", "tv_token": ""})
if not secrets_store.data["local_token"]:
    secrets_store.update({"local_token": secrets.token_urlsafe(32)})
for store in (settings, apps_store, profiles):
    if not store.path.exists():
        store.save()


def api_key(name):
    """A key saved in the UI wins over one in .env."""
    value = secrets_store.data.get(f"{name}_key") or os.environ.get(f"{name.upper()}_API_KEY", "")
    value = value.strip()
    if any(w in value.lower() for w in ("your_", "xxxx", "_here", "replace")):
        return ""
    return value


def migrate_legacy():
    """Carry over settings.json written by PULSE 1.x."""
    legacy = ROOT / "settings.json"
    if legacy.exists() and not (DATA / ".migrated").exists():
        try:
            mode = json.loads(legacy.read_text()).get("navigation_mode")
            if mode in ("spatial", "air_mouse"):
                settings.update({"navigation_mode": mode})
        except (ValueError, OSError):
            pass
        (DATA / ".migrated").touch()


# ---------- profiles & library ----------

def active_profile(data):
    for p in data["profiles"]:
        if p["id"] == data["active"]:
            return p
    data["active"] = data["profiles"][0]["id"]
    return data["profiles"][0]


def profile():
    return copy.deepcopy(active_profile(profiles.get()))


def visible_apps():
    """Apps in the active profile's order, with per-profile name/icon overrides."""
    p = profile()
    catalog = {a["id"]: a for a in apps_store.get()}
    order = [i for i in p["order"] if i in catalog] + [i for i in catalog if i not in p["order"]]
    out = []
    for app_id in order:
        a = dict(catalog[app_id])
        a["name"] = p["names"].get(app_id, a["name"])
        a["icon"] = p["icons"].get(app_id, a.get("icon", ""))
        a["hidden"] = app_id in p["hidden"]
        a["other"] = app_id in p["other"]
        out.append(a)
    return out


def find_app(query):
    q = (query or "").strip().lower()
    if not q:
        return None
    apps = visible_apps()
    squash = lambda s: "".join(c for c in s.lower() if c.isalnum())
    for a in apps:
        if q in (a["id"], a["name"].lower()) or squash(q) == squash(a["name"]):
            return a
    for a in apps:
        if len(squash(q)) >= 3 and squash(a["name"]).startswith(squash(q)):
            return a
    return None


def add_recent(app_id):
    def fn(data):
        p = active_profile(data)
        p["recents"] = ([app_id] + [r for r in p["recents"] if r != app_id])[:12]
    profiles.edit(fn)


def add_continue(entry):
    """entry: {key, app, title, url, image, position, duration}"""
    def fn(data):
        p = active_profile(data)
        old = next((c for c in p["continue"] if c["key"] == entry["key"]), {})
        merged = {**old, **{k: v for k, v in entry.items() if v not in (None, "")}, "seen": int(time.time())}
        p["continue"] = ([merged] + [c for c in p["continue"] if c["key"] != entry["key"]])[:30]
    profiles.edit(fn)


def purge_app(app_id):
    """Forget an app everywhere: its tile, order, name, icon, recents, Continue Watching and remote button mappings."""
    def profile(data):
        for p in data["profiles"]:
            for key in ("order", "hidden", "other", "recents"):
                p[key] = [a for a in p.get(key, []) if a != app_id]
            for key in ("names", "icons"):
                p.get(key, {}).pop(app_id, None)
            p["continue"] = [c for c in p.get("continue", []) if c.get("app") != app_id and c.get("addon") != app_id]
    profiles.edit(profile)

    def mapping(data):
        for taps in data.get("button_map", {}).values():
            for n, action in list(taps.items()):
                if action == f"app:{app_id}":
                    taps.pop(n)
    settings.edit(mapping)
    events.push("apps")
    events.push("history")


def report_addon_watch(addon_id, item):
    """Let a mounted add-on publish what the user is watching into Continue Watching.

    The item is untrusted: it is reduced to known fields, and only an http(s) address is kept as url.
    """
    if not isinstance(item, dict) or not re.fullmatch(r"[a-z0-9_-]{2,40}", str(addon_id)):
        raise ValueError("bad add-on watch report")
    text = lambda k, n=200: str(item.get(k) or "")[:n]

    def number(key):           # seconds; players report fractions (12.7), anything else counts as 0
        try:
            value = float(item.get(key) or 0)
        except (TypeError, ValueError):
            return 0
        return int(value) if 0 < value < 10**7 else 0
    ident = text("id") or text("video_id")
    if not ident:
        raise ValueError("item needs an id")
    url = text("url", 600)
    if urlparse(url).scheme not in ("http", "https"):
        url = ""
    title = text("title") or "Untitled"
    if item.get("type") == "series" or text("episode_title"):
        extra = " ".join(x for x in (text("season", 12), text("episode", 12)) if x)
        title = " · ".join(x for x in (title, extra or text("episode_title")) if x)
    poster = text("poster", 600)
    add_continue({"key": f"addon:{addon_id}:{ident}", "app": str(addon_id), "title": title, "url": url,
                  "image": poster if urlparse(poster).scheme in ("http", "https") or poster.startswith("/") else "",
                  "position": number("position"), "duration": number("duration"), "addon": str(addon_id),
                  "catalog": text("catalog", 40)})
    events.push("history")


# ---------- event bus (polled by the TV UI and the phone remote) ----------

class Events:
    def __init__(self):
        self.items = deque(maxlen=100)
        self.seq = 0
        self.lock = threading.Lock()

    def push(self, kind, **data):
        with self.lock:
            self.seq += 1
            self.items.append({"seq": self.seq, "kind": kind, **data})

    def since(self, seq):
        with self.lock:
            if seq < 0 or seq > self.seq:
                return self.seq, []
            return self.seq, [e for e in self.items if e["seq"] > seq]


events = Events()
