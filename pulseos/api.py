# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""HTTP API for the TV interface and the phone remote."""
import base64
import io
import json
import re
import time
import uuid
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, Response, abort, g, jsonify, request, send_file, send_from_directory
from werkzeug.utils import secure_filename

from . import REMOTE_LATEST, REMOTE_MIN, __version__, actions, addons, ambilight, content, core, security, services, system, voice, wallpapers, widgets
from .agent import LLMError, agent, wake
from .browser import browser
from .cec import bridge
from .core import DATA, REMOTE, ROOT, STATIC, WEB, events
from .integrity import check, guard
from .player import player
from .remote_input import ACTIONS, DEFAULT_MAP, overlay, perform, router
from .updates import RELEASE_REPO, updates

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024 * 1024
hooks = {"ui_ready": lambda: None, "restart": lambda: None, "pointer": lambda: None}

PUBLIC = {"/api/ping", "/api/pair"}
VIDEO = (".mp4", ".webm", ".mkv", ".mov")
AMBIENT_STYLES = ("dynamic", "wallpapers", "scenes", "aurora")
ENUMS = {"appearance": ("scenes", "classic"), "scene": tuple(wallpapers.SCENES), "clock_style": ("duo", "rounded", "tall"),
         "clock_size": ("big", "small"), "clock_align": ("auto", "left", "center", "right"),
         "navigation_mode": ("spatial", "air_mouse"), "volume_mode": ("standard", "slow", "single"),
         "weather_provider": ("open-meteo", "met-norway", "wttr"), "units": ("metric", "imperial"),
         "panel_background": ("blur", "clear"), "power_action": ("menu", "screen_off", "tv_off", "sleep"),
         "update_channel": ("releases", "debug-releases")}
RANGES = {"dock_scale": (50, 150), "dock_rows": (1, 3), "air_speed": (10, 120), "repeat_delay": (150, 1500),
          "repeat_interval": (40, 600), "idle_minutes": (1, 120), "screen_off_minutes": (0, 240), "prayer_method": (0, 23)}


def clean_settings(patch):
    """Keep only known settings with the right type and range."""
    out = {}
    for key, value in (patch or {}).items():
        default = core.DEFAULT_SETTINGS.get(key)
        if key not in core.DEFAULT_SETTINGS:
            continue
        if isinstance(default, bool):
            if not isinstance(value, bool):
                continue
        elif isinstance(default, int):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            value = int(value)
            if key in RANGES:
                value = max(RANGES[key][0], min(RANGES[key][1], value))
        elif not isinstance(value, type(default)):
            continue
        if key in ENUMS and value not in ENUMS[key]:
            continue
        if key == "agent":
            current = core.settings.get()["agent"]
            value = {**current, **{k: v for k, v in value.items() if k in current and type(v) is type(current[k])}}
        if key == "agent":
            if value.get("voice_gender") not in ("male", "female"):
                value["voice_gender"] = "male"
            if value.get("voice_engine") not in ("natural", "online"):
                value["voice_engine"] = "natural"
            value["effect_size"] = max(10, min(120, value.get("effect_size", 40)))
        if key == "ambilight":
            value = ambilight.clean(core.settings.get()["ambilight"], value)
        if key == "ambient":
            value = {**core.settings.get()["ambient"], **value}
            if value.get("style") not in AMBIENT_STYLES or not isinstance(value.get("interval"), int) or isinstance(value["interval"], bool):
                continue
            value["interval"] = max(5, min(120, value["interval"]))
        if key == "location":
            try:
                value = {"name": str(value["name"])[:60], "lat": float(value["lat"]), "lon": float(value["lon"]),
                         "country": str(value.get("country", ""))[:2]}
            except (KeyError, TypeError, ValueError):
                continue
        if key == "wallpaper":
            value = {**core.settings.get()["wallpaper"], **value}
            if (value.get("mode") not in ("scene", "custom", "folder", "reddit") or not isinstance(value.get("files"), list)
                    or not isinstance(value.get("subreddits"), list) or not isinstance(value.get("interval"), int)):
                continue
        if key == "widgets":
            value = [w for w in value if w in widgets.ALL]
        if key == "football_leagues":
            value = [str(v) for v in value if re.fullmatch(r"[A-Za-z0-9._]{2,30}", str(v))]
        if key == "button_map":
            value = {k: {n: a for n, a in v.items() if n in ("1", "2", "3") and valid_action(a)}
                     for k, v in value.items() if isinstance(v, dict) and re.fullmatch(r"[a-z0-9]{1,16}", k)}
        if key == "inputs":
            value = {k: {"name": str(v.get("name", ""))[:30], "hidden": bool(v.get("hidden"))}
                     for k, v in value.items() if isinstance(v, dict)}
        if key in ("language", "region", "news_country") and not re.fullmatch(r"[A-Za-z]{2}(-[A-Za-z]{2})?", value):
            continue
        out[key] = value
    return out


def valid_action(action):
    return isinstance(action, str) and (action in ACTIONS or bool(re.fullmatch(r"(app:[\w-]{1,40}|key:[\w ]{1,20})", action)))


def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def ok(**extra):
    return jsonify({"ok": True, **extra})


def fail(message, code=400):
    return jsonify({"ok": False, "error": message}), code


def local_only(fn):
    @wraps(fn)
    def inner(*args, **kwargs):
        if g.role != "local":
            return fail("Only available on the TV", 403)
        return fn(*args, **kwargs)
    return inner


# ---------- security ----------

@app.before_request
def guard_request():
    if not security.host_allowed(request.host):
        abort(403)
    g.role = None
    path = request.path
    if request.method == "OPTIONS":
        return Response(status=204)
    protected = path.startswith(("/api/", "/media/")) and path not in PUBLIC
    if path.startswith("/addon/") and not security.is_loopback(request.remote_addr or ""):
        # An add-on is code on this device: only the TV, or a phone that has been paired, may reach it.
        protected = True
    if protected:
        token = request.headers.get("X-Pulse-Token", "")
        if not token and request.method == "GET":
            token = request.args.get("t", "")  # <img> and <video> cannot send headers
        g.role = security.token_role(token, request.remote_addr or "")
        if not g.role:
            return fail("Not paired", 401)


@app.after_request
def headers(response):
    origin = request.headers.get("Origin", "")
    if origin in security.APP_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Pulse-Token"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
        response.headers["Vary"] = "Origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if not (request.path.startswith("/addon/") and response.headers.get("X-Frame-Options")):
        response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith("/api/") or request.path == "/":
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------- pages and files ----------

@app.get("/")
def index():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    token = core.secrets_store.data["local_token"] if security.is_loopback(request.remote_addr or "") else ""
    if not token:
        return Response('<meta http-equiv="refresh" content="0;url=/remote/">', mimetype="text/html")
    return Response(html.replace("__PULSE_TOKEN__", token), mimetype="text/html")


@app.get("/web/<path:name>")
def web_file(name):
    return send_from_directory(WEB, name)


@app.get("/static/<path:name>")
def static_file(name):
    return send_from_directory(STATIC, name, max_age=86400)


@app.get("/remote")
@app.get("/remote/")
def remote_index():
    return send_from_directory(REMOTE, "index.html")


@app.get("/remote/<path:name>")
def remote_file(name):
    return send_from_directory(REMOTE, name)


@app.get("/media/file")
def media_file():
    path = wallpapers.allowed(request.args.get("path", ""))
    if not path:
        abort(404)
    response = send_file(path, max_age=3600)
    response.headers["Content-Security-Policy"] = "sandbox"
    return response


@app.get("/media/icon/<name>")
def media_icon(name):
    return send_from_directory(DATA / "icons", name)


@app.get("/media/cast/<name>")
def media_cast(name):
    return send_from_directory(wallpapers.CASTS, name)


@app.get("/media/ambient/<name>")
def media_ambient(name):
    return send_from_directory(wallpapers.AMBIENT, name)


@app.get("/media/appicon/<desktop>")
def media_appicon(desktop):
    entry = next((a for a in system.installed_apps() if a["desktop"] == desktop), None)
    path = system.icon_file(entry["icon"]) if entry else None
    if not path:
        return send_from_directory(STATIC, "server-logo.png")
    return send_file(path, max_age=86400)


# ---------- state ----------

@app.get("/api/ping")
def ping():
    return ok(name="PULSE", version=__version__,
              remote={"latest": REMOTE_LATEST, "min": REMOTE_MIN,
                      "download": f"https://github.com/{RELEASE_REPO}/releases/latest"})


def _news():
    """Set once after PULSE has been updated, until the popup is acknowledged. A first run or a downgrade is recorded silently."""
    s = core.settings.get()
    seen = s.get("seen_version", "")
    if seen == __version__ or not s.get("setup_done"):
        return None
    if not seen or addons.version_key(seen) > addons.version_key(__version__):
        core.settings.update({"seen_version": __version__})
        return None
    try:
        notes = json.loads((ROOT / "release.json").read_text(encoding="utf-8")).get("notes", "")
    except (OSError, ValueError):
        notes = ""
    return {"version": __version__, "previous": seen, "notes": str(notes)[:600]}


@app.post("/api/ack/news")
@local_only
def ack_news():
    core.settings.update({"seen_version": __version__})
    return ok()


@app.post("/api/ack/addons")
@local_only
def ack_addons():
    addons.clear_notices()
    return ok()


@app.get("/api/bootstrap")
def bootstrap():
    s = core.settings.get()
    return ok(version=__version__, role=g.role, settings=s, apps=core.visible_apps(), profiles=core.profiles.get(),
              keys={k: bool(core.api_key(k)) for k in ("groq", "tmdb", "youtube")},
              integrity=integrity_state(), updates=updates.status(), voices=voice.status(),
              addons=addons.listing(), news=_news(), addon_notices=addons.notices(),
              actions=ACTIONS, default_map=DEFAULT_MAP, ambient=actions.state["ambient"], seq=events.seq)


@app.get("/api/poll")
def poll():
    seq, items = events.since(request.args.get("since", -1, type=int))
    return ok(seq=seq, events=items, ambient=actions.state["ambient"], sleep_at=actions.state["sleep_at"],
              media=services.status, on_home=browser.on_home(), overlay=overlay.open, player=player.current())


@app.post("/api/settings")
def save_settings():
    patch = clean_settings(body())
    changed = "ambilight" in patch and patch["ambilight"] != core.settings.get()["ambilight"]
    core.settings.update(patch)
    if changed:
        core.spawn(ambilight.controller.apply, name="ambilight-apply")
    if {"caffeine", "screen_off_minutes"} & patch.keys():
        core.spawn(system.configure_display, name="display")
    if "navigation_mode" in patch:
        from .remote_input import mouse
        mouse.hide()
    if "show_pointer" in patch:
        hooks["pointer"]()
    if "agent" in patch:
        chosen = core.settings.get()["agent"]
        if chosen["voice_engine"] == "natural":
            core.spawn(voice.warm, chosen["voice_gender"], name="voice-warm")   # the first word should not wait for the model
    events.push("settings")
    return ok(settings=core.settings.get())


@app.post("/api/keys")
def save_keys():
    patch = {k: str(v).strip()[:300] for k, v in body().items() if k in ("groq_key", "tmdb_key", "youtube_key")}
    core.secrets_store.update(patch)
    agent._models = []
    events.push("settings")
    return ok(keys={k: bool(core.api_key(k)) for k in ("groq", "tmdb", "youtube")})


@app.get("/api/ambilight")
def ambilight_status():
    return ok(status=ambilight.controller.status(), token_set=bool(ambilight.token()), devices=ambilight.capture_devices())


@app.post("/api/ambilight/token")
def ambilight_token():
    core.secrets_store.update({"tv_token": str(body().get("token", "")).strip()[:200]})
    ambilight.controller.apply()
    events.push("settings")
    return ok(token_set=bool(ambilight.token()))


@app.post("/api/ambilight/test")
def ambilight_test():
    if not ambilight.controller.test_layout():
        return fail("Turn the light sync on first")
    return ok()


# ---------- apps and profiles ----------

def new_app(data):
    app_id = "u" + uuid.uuid4().hex[:8]
    if data.get("desktop"):
        entry = next((a for a in system.installed_apps() if a["desktop"] == data["desktop"]), None)
        if not entry:
            return None
        return {"id": app_id, "name": entry["name"][:40], "type": "native", "desktop": entry["desktop"],
                "icon": f"/media/appicon/{entry['desktop']}", "color": "#20232b"}
    url = str(data.get("url", "")).strip()
    if url and "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    name = str(data.get("name", "")).strip()[:40]
    if parsed.scheme not in ("http", "https") or not parsed.hostname or not name:
        return None
    return {"id": app_id, "name": name, "url": url, "icon": "", "color": "#2b3350"}


@app.get("/api/apps")
def list_apps():
    return ok(apps=core.visible_apps())


@app.get("/api/installed")
def installed():
    return ok(apps=system.installed_apps())


@app.post("/api/apps")
def add_app():
    item = new_app(body())
    if not item:
        return fail("Give a name and a valid web address")
    core.apps_store.edit(lambda d: d.append(item))
    events.push("apps")
    return ok(app=item)


@app.post("/api/apps/reset")
def reset_apps():
    core.profiles.edit(lambda d: core.active_profile(d).update(order=[], hidden=[], other=[], names={}, icons={}))
    core.apps_store.edit(lambda d: d.extend(a for a in core.DEFAULT_APPS if a["id"] not in {x["id"] for x in d}))
    events.push("apps")
    return ok()


@app.post("/api/apps/<app_id>")
def edit_app(app_id):
    data = body()
    verb = data.get("action")
    if app_id not in {a["id"] for a in core.apps_store.get()}:
        return fail("Unknown app", 404)

    def fn(d):
        p = core.active_profile(d)
        if verb == "rename":
            name = str(data.get("name", "")).strip()[:40]
            p["names"][app_id] = name
            if not name:
                del p["names"][app_id]
        elif verb == "icon":
            icon = str(data.get("icon", ""))
            if icon.startswith("/media/icon/"):
                p["icons"][app_id] = icon
            else:
                p["icons"].pop(app_id, None)
        elif verb == "move":
            order = [a["id"] for a in core.visible_apps()]
            # Move within the same shelf (dock or Other apps).
            shelf = [a["id"] for a in core.visible_apps() if a["other"] == (app_id in p["other"]) and not a["hidden"]]
            if app_id in shelf:
                i = shelf.index(app_id)
                j = max(0, min(len(shelf) - 1, i + (1 if data.get("delta", 1) > 0 else -1)))
                a, b = order.index(app_id), order.index(shelf[j])
                order[a], order[b] = order[b], order[a]
                p["order"] = order
        elif verb in ("hide", "other"):
            key = "hidden" if verb == "hide" else "other"
            p[key] = [i for i in p[key] if i != app_id]
            if data.get("value", True):
                p[key].append(app_id)

    core.profiles.edit(fn)
    events.push("apps")
    return ok(apps=core.visible_apps())


@app.delete("/api/apps/<app_id>")
def delete_app(app_id):
    core.apps_store.edit(lambda d: d.__setitem__(slice(None), [a for a in d if a["id"] != app_id]))
    events.push("apps")
    return ok()


@app.post("/api/icon")
def save_icon():
    m = re.fullmatch(r"data:image/png;base64,([A-Za-z0-9+/=]+)", str(body().get("image", "")))
    if not m or len(m.group(1)) > 3_000_000:
        return fail("Invalid image")
    raw = base64.b64decode(m.group(1))
    if not raw.startswith(b"\x89PNG"):
        return fail("Invalid image")
    name = f"{uuid.uuid4().hex[:12]}.png"
    (DATA / "icons" / name).write_bytes(raw)
    return ok(icon=f"/media/icon/{name}")


@app.post("/api/profiles")
def edit_profiles():
    data = body()
    verb = data.get("action")

    def fn(d):
        ids = [p["id"] for p in d["profiles"]]
        target = data.get("id")
        name = str(data.get("name", "")).strip()[:24]
        color = data.get("color") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(data.get("color"))) else "#4f8cff"
        if verb == "add" and len(ids) < 3 and name:
            p = core.default_profile(name, color)
            d["profiles"].append(p)
            d["active"] = p["id"]
        elif verb == "switch" and target in ids:
            d["active"] = target
        elif verb == "edit" and target in ids:
            p = d["profiles"][ids.index(target)]
            p.update(name=name or p["name"], color=color)
        elif verb == "delete" and target in ids and len(ids) > 1:
            d["profiles"] = [p for p in d["profiles"] if p["id"] != target]
            core.active_profile(d)
        else:
            return False
        return True

    if not core.profiles.edit(fn):
        return fail("Not possible (up to 3 profiles, at least 1)")
    events.push("apps")
    return ok(profiles=core.profiles.get())


# ---------- content ----------

@app.get("/api/home")
def home_data():
    p = core.profile()
    return ok(continue_watching=p["continue"][:15], recents=p["recents"])


@app.get("/api/rails")
def rails():
    return ok(rails=content.home_rails())


@app.post("/api/continue")
def edit_continue():
    data = body()
    entry = next((c for c in core.profile()["continue"] if c["key"] == data.get("key")), None)
    if not entry:
        return fail("Not found", 404)
    if data.get("action") == "remove":
        core.profiles.edit(lambda d: core.active_profile(d).update(
            {"continue": [c for c in core.active_profile(d)["continue"] if c["key"] != entry["key"]]}))
        events.push("history")
        return ok()
    if entry["key"].startswith("yt:"):
        position = entry.get("position", 0)
        if position > entry.get("duration", 0) * 0.95:
            position = 0
        return ok() if actions.play_youtube(entry["key"][3:], position) else fail("Browser unavailable", 503)
    done = actions.launch(entry["app"], entry["url"]) or actions.open_url(entry["url"])
    return ok() if done else fail("Browser unavailable", 503)


@app.get("/api/search")
def search():
    return ok(**content.search(request.args.get("q", "")))


@app.get("/api/suggest")
def suggest():
    return ok(suggestions=content.suggestions(request.args.get("q", "")[:80]))


@app.get("/api/widget/<widget_id>")
def widget(widget_id):
    if widget_id not in widgets.ALL:
        return fail("Unknown widget", 404)
    return ok(widget=widgets.get(widget_id))


@app.get("/api/geocode")
def geocode():
    return ok(places=widgets.geocode(request.args.get("q", "")[:60]))


@app.get("/api/wallpaper")
def wallpaper():
    return ok(wallpaper=wallpapers.current())


@app.get("/api/ambient/sources")
def ambient_sources():
    """Backgrounds ambient mode can fade between: the pictures in the ambient folder, plus the built-in scenes."""
    return ok(images=[p["url"] for p in wallpapers.ambient_photos()][:300], scenes=wallpapers.SCENES)


@app.get("/api/ambient/photos")
def ambient_photos():
    return ok(photos=wallpapers.ambient_photos(), folder=str(wallpapers.AMBIENT))


@app.delete("/api/ambient/photos/<name>")
def ambient_photo_remove(name):
    path = wallpapers.AMBIENT / name
    if name != Path(name).name or name.startswith(".") or not path.is_file():
        return fail("No such photo", 404)
    path.unlink(missing_ok=True)
    return ok()


@app.post("/api/cast/done")
def cast_done():
    """The TV closed a cast: delete its file."""
    name = str(body().get("name", ""))
    if name == Path(name).name and not name.startswith("."):
        (wallpapers.CASTS / name).unlink(missing_ok=True)
    return ok()


@app.post("/api/wallpaper/next")
def wallpaper_next():
    wallpapers.next_wallpaper()
    events.push("wallpaper")
    return ok()


@app.get("/api/library")
def library():
    return ok(files=wallpapers.library(wallpapers.ICONS if request.args.get("kind") == "icons" else wallpapers.IMAGES),
              roots=[str(r) for r in wallpapers.roots()])


@app.post("/api/upload")
def upload():
    """Receive a picture or video from the phone: to cast (shown once, then deleted), or to keep as a wallpaper
    or an ambient-mode photo."""
    f = request.files.get("file")
    purpose = request.form.get("purpose", "cast")
    if not f or not f.filename:
        return fail("No file")
    ext = Path(f.filename).suffix.lower()
    images = wallpapers.IMAGES
    if ext not in images + (VIDEO if purpose == "cast" else ()):
        return fail("Unsupported file type")
    stem = secure_filename(Path(f.filename).stem)[:60] or uuid.uuid4().hex[:8]
    if purpose == "wallpaper":
        path = DATA / "wallpapers" / f"{stem}{ext}"
        f.save(path)
        events.push("wallpaper")
        return ok(path=str(path))
    if purpose == "ambient":
        path = wallpapers.AMBIENT / f"{stem}-{uuid.uuid4().hex[:6]}{ext}"
        f.save(path)
        return ok(name=path.name)
    if purpose != "cast":
        return fail("Unknown purpose")
    wallpapers.clear_casts()          # only the newest cast exists at any time
    name = f"{stem}-{uuid.uuid4().hex[:6]}{ext}"
    f.save(wallpapers.CASTS / name)
    actions.touch()
    actions.go_home("home")
    events.push("cast", url=f"/media/cast/{name}", type="video" if ext in VIDEO else "image")
    return ok()


# ---------- control ----------

@app.post("/api/launch")
def launch():
    data = body()
    done = actions.launch(data.get("app", ""), data.get("url")) if data.get("app") else actions.open_url(data.get("url", ""))
    return ok() if done else fail("Could not open", 400)


@app.post("/api/key")
def key():
    name = str(body().get("key", ""))
    if not re.fullmatch(r"[a-z0-9]{1,12}", name):
        return fail("Unknown key")
    phase = body().get("phase")
    if phase == "down":          # the phone's finger went down: a long press is possible
        router.press(name)
    elif phase == "up":
        router.let_go(name)
    else:
        router.tap(name)
    return ok()


@app.post("/api/action")
def action():
    name = body().get("action", "")
    if not valid_action(name) or name == "default":
        return fail("Unknown action")
    actions.touch()
    perform(name)
    return ok()


@app.post("/api/text")
def text():
    data = body()
    actions.touch()
    browser.type_text(str(data.get("text", ""))[:2000])
    if data.get("enter"):
        browser.key("ok")
    return ok()


@app.post("/api/pointer")
def pointer():
    from .remote_input import mouse
    data = body()
    actions.touch()
    try:
        dx, dy, scroll = (max(-800, min(800, float(data.get(k, 0)))) for k in ("dx", "dy", "scroll"))
    except (TypeError, ValueError):
        return fail("Bad pointer data")
    if dx or dy:
        mouse.move(dx, dy)
    if scroll:
        browser.mouse("scroll", mouse.x, mouse.y, dy=scroll)
    if data.get("click"):
        mouse.click()
    return ok()


@app.post("/api/media")
def media():
    data = body()
    if data.get("command") not in ("play", "pause", "playpause", "seek"):
        return fail("Unknown command")
    return ok() if actions.media(data["command"], int(data.get("value", 0))) else fail("Nothing is playing", 409)


@app.get("/api/player")
def player_state():
    return ok(player=player.current())


@app.post("/api/player/control")
def player_control():
    data = body()
    if player.control(data.get("command"), data.get("value")):
        return ok()
    return fail("The player did not take that", 409)


@app.post("/api/volume")
def set_volume():
    d = body()
    level = d.get("level") if isinstance(d.get("level"), (int, float)) else None
    delta = d.get("delta") if isinstance(d.get("delta"), (int, float)) else None
    mute = d.get("mute") if d.get("mute") in (True, False, "toggle") else None
    return ok(volume=actions.volume(delta=delta, level=level, mute=mute))


@app.post("/api/power")
def power():
    action = body().get("action", "")
    if action in ("shutdown", "restart") and updates.status()["progress"]["state"] == "running":
        return fail("System updates are still installing. Try again when they have finished.", 409)
    done, error = actions.power(action)
    return ok() if done else fail(error or "Failed", 500)


@app.post("/api/sleep")
def sleep():
    try:
        return ok(sleep_at=actions.sleep_timer(int(body().get("minutes", 0))))
    except (TypeError, ValueError):
        return fail("Bad number")


@app.post("/api/ambient")
def ambient():
    on = bool(body().get("on"))
    actions.state["last_input"] = time.time()
    actions.state["ambient"] = on
    events.push("ambient", on=on)
    return ok()


@app.get("/api/screenshot")
def screenshot():
    image = browser.screenshot(50)
    if not image:
        return fail("Screen not available", 503)
    return send_file(io.BytesIO(base64.b64decode(image)), mimetype="image/jpeg")


@app.post("/api/cast")
def cast_url():
    url = str(body().get("url", "")).strip()
    return ok() if actions.open_url(url) else fail("Enter a full http or https address")


# ---------- system ----------

@app.get("/api/system")
def system_info():
    return ok(volume=system.volume(), memory=system.memory(), temperature=system.temperature(),
              wifi=system.wifi_status(), cec=bridge.status(), audio=system.audio_outputs(),
              ip=system.ip_address(), wake=wake.status, native=system.native_running())


@app.route("/api/wifi", methods=["GET", "POST"])
def wifi():
    if request.method == "GET":
        return ok(networks=system.wifi_networks(bool(request.args.get("scan"))), status=system.wifi_status())
    data = body()
    if "enabled" in data:
        system.wifi_radio(bool(data["enabled"]))
        return ok()
    done, message = system.wifi_connect(str(data.get("ssid", "")), str(data.get("password", "")))
    return ok() if done else fail(message or "Could not connect")


@app.route("/api/bluetooth", methods=["GET", "POST"])
def bluetooth():
    if request.method == "GET":
        return ok(**(system.bluetooth_scan() if request.args.get("scan") else system.bluetooth_status()))
    data = body()
    if "powered" in data:
        done = system.bluetooth_power(bool(data["powered"]))
    else:
        done = system.bluetooth_device(data.get("mac"), data.get("action"))
    return ok() if done else fail("Bluetooth action failed")


@app.post("/api/audio")
def audio():
    return ok() if system.set_audio_output(body().get("id")) else fail("Unknown output")


@app.route("/api/inputs", methods=["GET", "POST"])
def inputs():
    if request.method == "GET":
        return ok(inputs=bridge.inputs())
    return ok() if bridge.switch_input(body().get("address")) else fail("CEC is not connected", 503)


@app.post("/api/cec")
def cec_control():
    verb = body().get("action")
    if verb == "reconnect":
        bridge.reconnect()
        return ok()
    if verb in ("tv_on", "tv_off"):
        return ok() if bridge.tv_power(verb == "tv_on") else fail("CEC is not connected", 503)
    return fail("Unknown action")


@app.post("/api/capture")
def capture():
    """Wait for the next remote button, for the button mapper."""
    router.capture = {} if body().get("on", True) else None
    if router.capture is not None:
        token = router.capture
        def expire():
            time.sleep(15)
            if router.capture is token:
                router.capture = None
        core.spawn(expire, name="capture-timeout")
    return ok()


# ---------- integrity and updates ----------

def integrity_state():
    status = check.status()
    return {**status, "pending": guard.pending() and not status["skipped"]}


@app.get("/api/integrity")
def integrity_status():
    return ok(**integrity_state())


@app.post("/api/integrity/<verb>")
def integrity_action(verb):
    fn = {"start": check.start, "repair": check.repair, "ack": check.acknowledge,
          "skip": check.skip}.get(verb)
    if not fn:
        return fail("Unknown action", 404)
    return ok() if fn() else fail("A check is still running", 409)


@app.get("/api/updates")
def update_status():
    return ok(**updates.status())


@app.post("/api/updates/<verb>")
def update_action(verb):
    if verb == "check":
        core.spawn(lambda: (updates.check(), updates.check_app()), name="check")
    elif verb == "apply":
        if check.status()["running"] or check.status()["repairing"]:
            return fail("Wait for the integrity check to finish", 409)
        done, error = updates.apply()
        if not done:
            return fail(error or "Could not start the update", 500)
    elif verb == "snooze":
        updates.snooze(body().get("hours", 24))
    elif verb == "app":
        if not updates.app.get("latest"):
            return fail("PULSE is up to date", 409)
        updates.app["error"] = ""
        core.spawn(updates.apply_app, hooks["restart"], name="app-update")
    else:
        return fail("Unknown action", 404)
    return ok()


# ---------- agent ----------

@app.post("/api/agent")
def agent_text():
    data = body()
    return ok(**agent.handle(str(data.get("text", "")), speak=bool(data.get("speak", True))))


@app.post("/api/agent/listening")
def agent_listening():
    """A microphone started or stopped: hold the agent's voice while the user talks, and show the listening light."""
    data = body()
    try:
        ttl = max(1, min(60, int(data.get("ttl") or 45)))
    except (TypeError, ValueError):
        ttl = 45
    agent.set_listening(bool(data.get("on")), ttl)
    return ok()


@app.get("/api/agent/picks")
def agent_picks():
    return ok(heading=agent.picks.get("heading", ""), query=agent.picks.get("query", ""), items=agent.picks.get("items", []))


@app.get("/api/voice")
def voice_status():
    return ok(**voice.status())


@app.post("/api/voice/download")
def voice_download():
    gender = body().get("gender")
    if gender not in voice.VOICES:
        return fail("Unknown voice")
    return ok(started=voice.download(gender))


@app.post("/api/voice/test")
def voice_test():
    gender = core.settings.get()["agent"]["voice_gender"]
    text = f"Hi, I am PULSE. This is my {'male' if gender == 'male' else 'female'} voice. How does it sound?"
    agent.reply_sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", text) if x.strip()]
    if not agent.speaker.say(text):
        agent.reply_sentences = []
        return fail("Spoken replies are off, or Do not disturb is on")
    return ok()


@app.post("/api/transcribe")
def transcribe():
    f = request.files.get("audio")
    if not f:
        return fail("No audio")
    agent.set_listening(False)
    try:
        with agent.busy():
            return ok(text=agent.transcribe(f.read(15_000_000)))
    except LLMError as e:
        return fail(str(e), 502)


@app.post("/api/agent/voice")
def agent_voice():
    f = request.files.get("audio")
    if not f:
        return fail("No audio")
    audio = f.read(15_000_000)
    ext = Path(f.filename or "").suffix.lower()
    agent.set_listening(False)               # the user has finished talking
    with agent.busy():                       # speech-to-text counts as thinking
        try:
            heard = agent.transcribe(audio, "speech" + (ext if ext in (".webm", ".ogg", ".mp4", ".m4a", ".wav") else ".webm"))
        except LLMError as e:
            return fail(str(e), 502)
        if not heard:
            return fail("I did not hear anything")
        return ok(heard=heard, **agent.handle(heard))


# ---------- add-ons ----------

def _addon_package(path):
    """A .pulseaddon file inside a folder the TV may read (Downloads, USB sticks, uploads)."""
    try:
        p = Path(path).resolve(strict=True)
    except (OSError, ValueError, RuntimeError):
        return None
    if p.suffix.lower() != ".pulseaddon" or not p.is_file():
        return None
    return p if any(p.is_relative_to(r.resolve()) for r in wallpapers.roots()) else None


@app.get("/api/addons")
def addons_list():
    return ok(addons=addons.listing())


@app.get("/api/addons/<addon_id>/search")
def addons_search(addon_id):
    """Search inside one add-on for the Search screen. Slow add-ons only delay their own row."""
    q = request.args.get("q", "").strip()
    catalog = request.args.get("catalog", "").strip() or None
    try:
        res = addons.search_addon(addon_id, q, catalog=catalog, app=app)
    except addons.AddonError as e:
        return fail(str(e), 404)
    return ok(**res)          # res["ok"] is False when the add-on failed or needs a sign-in (auth_required)


@app.get("/api/addons/packages")
@local_only
def addons_packages():
    found = []
    for root in wallpapers.roots():
        for depth in ("*", "*/*"):
            for p in root.glob(depth + ".pulseaddon"):
                if p.is_file():
                    found.append({"path": str(p), "name": p.name, "size": p.stat().st_size})
    return ok(packages=found[:40])


@app.post("/api/addons/upload")
def addons_upload():
    """A paired phone sends an add-on file. It only waits: installing is confirmed on the TV."""
    f = request.files.get("file")
    if not f or not (f.filename or "").lower().endswith(".pulseaddon"):
        return fail("Choose a .pulseaddon file")
    tmp = DATA / "uploads" / f"incoming-{uuid.uuid4().hex[:8]}.pulseaddon"
    f.save(tmp)
    try:
        token, info = addons.stage(tmp)
    except addons.AddonError as e:
        return fail(str(e))
    finally:
        tmp.unlink(missing_ok=True)
    events.push("addon_staged", token=token, manifest=info["manifest"], requirements=info["requirements"],
                action=info["action"], installed_version=info["installed_version"], compat=info["compat"])
    return ok(token=token, manifest=info["manifest"])


@app.post("/api/addons/inspect")
@local_only
def addons_inspect():
    path = _addon_package(body().get("path", ""))
    if not path:
        return fail("That file cannot be used")
    try:
        token, info = addons.stage(path)
    except addons.AddonError as e:
        return fail(str(e))
    return ok(token=token, manifest=info["manifest"], requirements=info["requirements"], installed=info["installed"],
              action=info["action"], installed_version=info["installed_version"], compat=info["compat"])


@app.get("/api/addons/staged/<token>")
@local_only
def addons_staged(token):
    entry = addons.staged(token)
    if not entry:
        return fail("This add-on is no longer waiting. Send it again.", 404)
    info = addons.inspect_package(entry[0])
    return ok(manifest=entry[1], requirements=info["requirements"], action=info["action"], installed_version=info["installed_version"], compat=info["compat"])


@app.post("/api/addons/install")
@local_only
def addons_install():
    entry = addons.staged(str(body().get("token", "")))
    if not entry:
        return fail("This add-on is no longer waiting. Send it again.", 404)
    try:
        manifest = addons.install(entry[0])
    except addons.AddonError as e:
        return fail(str(e))
    Path(entry[0]).unlink(missing_ok=True)
    return ok(manifest=manifest, restart=True)


@app.post("/api/addons/<addon_id>")
@local_only
def addons_edit(addon_id):
    action = body().get("action")
    if addon_id not in addons.installed_ids():
        return fail("Unknown add-on", 404)
    if action in ("enable", "disable"):
        addons.set_enabled(addon_id, action == "enable")
    elif action == "remove":
        addons.remove(addon_id)
    else:
        return fail("Unknown action")
    return ok(restart=True)


@app.post("/api/restart-pulse")
@local_only
def restart_pulse():
    """Restart PULSE itself (not the Pi), for example to load a new add-on."""
    core.spawn(lambda: (time.sleep(0.8), hooks["restart"]()), name="restart-request")
    return ok()


# ---------- pairing, backup, UI ----------

@app.post("/api/pair")
def pair():
    data = body()
    token, error = security.pair(data.get("pin", ""), data.get("name", "Phone"))
    if not token:
        time.sleep(1)
        return fail(error, 403)
    events.push("paired")
    return ok(token=token)


@app.post("/api/pair/start")
@local_only
def pair_start():
    pin, ttl = security.start_pairing()
    url = f"http://{system.ip_address() or 'pulse.local'}:{core.PORT}/remote/"
    qr = ""
    try:
        import segno
        qr = segno.make(f"{url}#pin={pin}").svg_data_uri(scale=6, border=2, light="#fff")
    except ImportError:
        pass
    return ok(pin=pin, ttl=ttl, url=url, qr=qr)


@app.post("/api/pair/stop")
@local_only
def pair_stop():
    security.stop_pairing()
    return ok()


@app.get("/api/devices")
def devices():
    return ok(devices=security.devices())


@app.delete("/api/devices/<device_id>")
def remove_device(device_id):
    security.revoke(device_id)
    return ok()


def backup_data():
    """Everything the user configured. API keys and paired phones are left out."""
    return {"pulse_backup": 1, "settings": core.settings.get(), "apps": core.apps_store.get(), "profiles": core.profiles.get()}


@app.get("/api/backup")
def backup():
    return Response(json.dumps(backup_data(), indent=2), mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=pulse-settings.json"})


BACKUP_FILE = Path.home() / "Downloads" / "pulse-settings.json"


@app.post("/api/backup")
def backup_save():
    BACKUP_FILE.parent.mkdir(exist_ok=True)
    core.write_atomic(BACKUP_FILE, json.dumps(backup_data(), indent=2))
    return ok(path=str(BACKUP_FILE))


def valid_backup(data):
    try:
        assert data["pulse_backup"] == 1 and isinstance(data["settings"], dict)
        for a in data["apps"]:
            assert re.fullmatch(r"[\w-]{1,40}", a["id"]) and isinstance(a["name"], str)
            if a.get("type") == "native":
                assert re.fullmatch(r"[\w.+ -]+\.desktop", a["desktop"])
            else:
                assert urlparse(a["url"]).scheme in ("http", "https")
        template = core.default_profile()
        assert 1 <= len(data["profiles"]["profiles"]) <= 3
        for p in data["profiles"]["profiles"]:
            assert all(isinstance(p[k], type(v)) for k, v in template.items())
        assert isinstance(data["profiles"]["active"], str)
        return True
    except (AssertionError, KeyError, TypeError):
        return False


@app.post("/api/restore")
def restore():
    data = body()
    if not data:
        try:
            data = json.loads(BACKUP_FILE.read_text())
        except (OSError, ValueError):
            return fail("No readable backup in Downloads")
    if not valid_backup(data):
        return fail("This is not a valid PULSE backup")
    core.settings.update(clean_settings(data["settings"]))
    core.spawn(ambilight.controller.apply, name="ambilight-apply")
    hooks["pointer"]()
    core.apps_store.edit(lambda d: d.__setitem__(slice(None), data["apps"]))
    core.profiles.edit(lambda d: d.update(data["profiles"]))
    events.push("settings")
    events.push("apps")
    return ok()


@app.post("/api/ui/ready")
@local_only
def ui_ready():
    hooks["ui_ready"]()
    return ok()


@app.post("/api/overlay/close")
def overlay_close():
    if overlay.open:
        overlay.close()
    return ok()
