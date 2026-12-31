# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Demo add-on for PULSE: a small catalogue of Blender open movies.

It shows every part of the add-on contract (docs/ADDONS.md) in one place, so copy it to start your own:

* register()          mounts a Flask blueprint under /addon/<id>/ and returns the tile icon and a search hook
* GET  /              the TV page (static/index.html): D-pad navigation, ?search=, ?play=, ?play_query=, ?catalog=
* GET  /api/search    the search contract PULSE's Search screen uses (direct_search)
* GET  /api/catalog   everything, for the page's first screen
* POST /api/progress  the page reports playback; the add-on keeps it and tells PULSE (Continue Watching)
* POST /api/now       what is playing, for the phone remote (core.report_player); /api/now/clear when it closes
* GET  /poster/<id>.svg  generated posters, so the demo ships no pictures

Nothing here knows its own id: it is read from manifest.json, so a copy only needs a new manifest.
"""
import json
import threading
import time
from html import escape
from pathlib import Path

from flask import Blueprint, abort, jsonify, request, send_from_directory

HERE = Path(__file__).resolve().parent
MANIFEST = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
ADDON_ID = MANIFEST["id"]
CATALOG = json.loads((HERE / "catalog.json").read_text(encoding="utf-8"))
ITEMS = {item["id"]: item for item in CATALOG["items"]}


class Progress:
    """Where each film was left, kept in the add-on's own data folder (data_dir)."""

    def __init__(self, folder):
        self.path = Path(folder) / "progress.json"
        self.lock = threading.Lock()
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def get(self, item_id):
        return self.data.get(item_id, {})

    def set(self, item_id, position, duration):
        with self.lock:
            self.data[item_id] = {"position": position, "duration": duration, "at": int(time.time())}
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data), encoding="utf-8")
            tmp.replace(self.path)


def make_addon(prefix, core=None, data_dir=None):
    """Build the blueprint and the search function for an add-on mounted at `prefix` (/addon/<id>)."""
    progress = Progress(data_dir or HERE)

    def play_url(item, base_url=""):
        # An absolute address is safest: PULSE opens it in the TV browser. A path under the prefix also works.
        return f"{(base_url or '').rstrip('/')}{prefix}/?play={item['id']}&catalog={item['catalog']}"

    def as_result(item, base_url=""):
        return {"id": item["id"], "addon_id": ADDON_ID, "title": item["title"], "type": item["type"],
                "catalog": item["catalog"], "provider": CATALOG["catalogs"].get(item["catalog"], ""),
                "year": item["year"], "rating": "", "desc": item["desc"],
                "poster": f"{prefix}/poster/{item['id']}.svg", "backdrop": "",
                "url": play_url(item, base_url), "play_url": play_url(item, base_url)}

    def search(query, catalog=None, base_url=None):
        """The search contract: every word of the query must appear in the title, description, genres or year."""
        words = str(query or "").lower().split()
        found = []
        for item in CATALOG["items"]:
            if catalog and item["catalog"] != catalog:
                continue
            text = " ".join([item["title"], item["desc"], " ".join(item["genres"]), item["year"]]).lower()
            if words and all(w in text for w in words):
                found.append(as_result(item, base_url))
        return {"ok": True, "addon_id": ADDON_ID, "query": query, "results": found}

    bp = Blueprint(ADDON_ID, __name__, static_folder="static", static_url_path="/static")

    @bp.get("/")
    def index():
        return send_from_directory(HERE / "static", "index.html")

    @bp.get("/api/search")
    def search_route():
        q = request.args.get("q", "").strip()
        if not q:
            return jsonify(ok=False, error="Missing q"), 400
        # An add-on that needs a sign-in would answer instead:
        #   return jsonify(ok=False, auth_required=True, error="Sign in first", auth_url=f"{prefix}/login"), 401
        return jsonify(search(q, request.args.get("catalog") or None, request.host_url))

    @bp.get("/api/catalog")
    def catalog():
        return jsonify(ok=True, attribution=CATALOG["attribution"],
                       results=[{**as_result(i, request.host_url), "video": i["video"], "qualities": i.get("qualities") or {"720p": i["video"]},
                                "resume": progress.get(i["id"]).get("position", 0)}
                                for i in CATALOG["items"]])

    @bp.post("/api/progress")
    def report():
        body = request.get_json(silent=True) or {}
        item = ITEMS.get(str(body.get("id", "")))
        if not item:
            return jsonify(ok=False, error="Unknown film"), 404
        try:
            position, duration = float(body.get("position", 0)), float(body.get("duration", 0))
        except (TypeError, ValueError):
            return jsonify(ok=False, error="Bad numbers"), 400
        progress.set(item["id"], position, duration)
        if core is not None:
            # Continue Watching on PULSE's Home screen. Choosing it opens the url, which resumes here.
            core.report_addon_watch(ADDON_ID, {
                "id": item["id"], "title": item["title"], "type": item["type"], "catalog": item["catalog"],
                "poster": f"http://127.0.0.1:{core.PORT}{prefix}/poster/{item['id']}.svg",
                "position": position, "duration": duration, "url": play_url(item, f"http://127.0.0.1:{core.PORT}")})
        return jsonify(ok=True)

    @bp.post("/api/now")
    def now():
        """The page says where its player is; the add-on adds what it knows about the title and tells PULSE."""
        body = request.get_json(silent=True) or {}
        item = ITEMS.get(str(body.get("id", "")))
        if not item:
            return jsonify(ok=False, error="Unknown film"), 404
        if core is not None:
            episode = item.get("episode") or {}
            state = {k: body.get(k) for k in ("position", "duration", "playing", "speed", "speeds", "audio", "audios",
                                              "quality", "qualities", "subtitles", "subtitle_options")}
            try:
                core.report_player({**state, "kind": "episode" if episode else "movie", "title": item["title"],
                                    "show": episode.get("show"), "season": episode.get("season"),
                                    "episode": episode.get("episode"), "poster": f"{prefix}/poster/{item['id']}.svg"})
            except ValueError as e:
                return jsonify(ok=False, error=str(e)), 400
        return jsonify(ok=True)

    @bp.post("/api/now/clear")
    def now_clear():
        if core is not None:
            core.clear_player()
        return jsonify(ok=True)

    @bp.get("/poster/<item_id>.svg")
    def poster(item_id):
        item = ITEMS.get(item_id) or abort(404)
        top, bottom = item["colors"]
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="400" height="600" viewBox="0 0 400 600">
<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{top}"/><stop offset="1" stop-color="{bottom}"/></linearGradient></defs>
<rect width="400" height="600" fill="url(#g)"/>
<text x="32" y="500" fill="#fff" font-family="sans-serif" font-size="40" font-weight="700">{escape(item['title'])}</text>
<text x="32" y="545" fill="#ffffffb0" font-family="sans-serif" font-size="24">{escape(item['year'])} · Blender open movie</text>
</svg>"""
        return svg, 200, {"Content-Type": "image/svg+xml", "Cache-Control": "max-age=86400"}

    return bp, search


def register(app, core=None, data_dir=None, url_prefix=None):
    """Called once by PULSE when it starts. Mount everything under url_prefix and describe the tile."""
    prefix = url_prefix or MANIFEST["mount_prefix"]
    bp, search = make_addon(prefix, core, data_dir)
    app.register_blueprint(bp, url_prefix=prefix)
    return {"app_tile": {"icon": f"{prefix}/static/icon.svg"},
            # Optional: PULSE calls this directly for its Search screen instead of the HTTP route.
            "search": search}
