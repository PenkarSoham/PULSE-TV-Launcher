# PULSE add-ons

An add-on is a ZIP file named `something.pulseaddon` that adds a web app to PULSE. PULSE mounts it, puts a tile on Home, can search and
play inside it by voice, and shows what it reports in Continue Watching. PULSE core never contains add-on specific code.

> **An add-on runs as Python code with PULSE's own rights.** There is no sandbox. Installing is confirmed on the TV, shows what the add-on
> asks for, and only trusted add-ons should be installed.

## Layout

```
manifest.json      required
addon.py           entry point (any .py name, set in the manifest)
requirements.txt   optional, plain package names only
templates/ static/ anything else the add-on needs
```

### manifest.json

```json
{
  "id": "mediabox",
  "name": "MediaBox Demo",
  "version": "1.0.0",
  "mount_prefix": "/addon/mediabox",
  "data_subdir": "addons/mediabox",
  "entrypoint": "addon.py",
  "tv_ui": true,
  "capabilities": ["tv_dpad", "continue_watching", "direct_search", "direct_play"],
  "app_tile": {"id": "mediabox", "name": "MediaBox", "category": "media", "tv_ui": true}
}
```

Rules PULSE enforces: `id` is 2-40 lowercase letters, digits, `-` or `_`; `mount_prefix` must be `/addon/<id>`; `data_subdir` must be
`addons/<id>`; the entry point must be a `.py` file inside the add-on; the ZIP may not contain links or paths that leave its folder, more
than 2000 files, or more than 150 MB unpacked. `requirements.txt` lines must be plain `name` or `name>=1.0` (no URLs, paths, options or
markers), and are installed with `pip --only-binary :all:` so that no `setup.py` runs.

## Entry point

```python
def register(app, core=None, data_dir=None, url_prefix=None):
    app.register_blueprint(my_blueprint, url_prefix=url_prefix)
    return {"app_tile": {"icon": f"{url_prefix}/static/icon.svg"}}
```

`register_addon(context)` with a dict `{"app", "core", "data_dir", "url_prefix"}` is accepted instead. `data_dir` is a persistent folder for the
add-on's own files. `core` offers only `PORT`, `HOME_URL`, `DATA`, `toast(text)` and `report_addon_watch(addon_id, item)`, and an add-on can only
report for its own id. PULSE loads add-ons when it starts, so installing, removing or switching one off restarts PULSE.

Add-on pages and APIs under `/addon/<id>/` are open to the TV itself; any other device must be paired (it needs the PULSE token).
An add-on that sets its own `X-Frame-Options` keeps it.

## TV remote

With `"tv_ui": true` the page draws its own D-pad interface and receives `ArrowUp/Down/Left/Right`, `Enter` and `Escape` unchanged (no air mouse,
no spatial navigation). **Back** calls `window.pulseOnBack()` if the page has it (return `true` if it handled the key); otherwise PULSE sends
an `Escape` key event, and if the page calls `preventDefault()` on it the key counts as handled. If neither handles it, PULSE returns to Home.

### D-pad helper

PULSE does not move focus for a `tv_ui` add-on, so a page with no navigation of its own would ignore the remote. The quickest fix is one line:

```html
<script src="/web/js/dpad.js"></script>
```

Arrows then move focus to the nearest button, link, input or `tabindex` element (ignoring anything hidden behind a player or dialog), Enter presses the
focused element, and the first element is focused on load (or the one marked `data-autofocus`). Keys the page handles itself (it calls
`preventDefault()`), and left/right inside a text field, are left alone. Pages that do their own navigation should not include it.
Add `window.pulseOnBack = () => ...` to close a player or dialog first; return `true` when handled.

## Continue Watching

```python
core.report_addon_watch("mediabox", {
    "id": "demo-movie-1", "title": "Big Buck Bunny", "type": "movie", "poster": "",
    "position": 42, "duration": 596, "catalog": "main",
    "url": "http://127.0.0.1:5000/addon/mediabox/?play=demo-movie-1&catalog=main"})
```

Items are stored under `addon:<id>:<item id>` (so a repeat replaces the old one), newest first. Choosing one on Home opens its `url`. Only `http(s)`
addresses are kept.

## Search and play from PULSE

PULSE opens these addresses, or calls the page functions if the add-on is already open:

| Action | Address | Page function |
|---|---|---|
| Search | `/addon/<id>/?search=<q>&catalog=<c>` | `window.pulseOpenSearch(q, catalog)` or `postMessage({type: "pulse:search", query, catalog})` |
| Play by id | `/addon/<id>/?play=<id>&catalog=<c>&ep=<episode>` | `window.pulsePlayContent(id, {catalog, episodeId})` |
| Play by title | `/addon/<id>/?play_query=<title>&catalog=<c>` | `window.pulsePlayContent(title, {catalog, searchFirst: true})` |

With the `direct_search` / `direct_play` capabilities, "search for bunny in MediaBox" and "play Sintel on MediaBox" work by voice, and the AI agent
gets matching tools.

## Install, remove

Settings → Add-ons, or `python -m pulseos.addons install|list|remove`. Add-ons live in `~/.local/share/pulse/addons/<id>/code`; their data is
`~/.local/share/pulse/addons/<id>/`. While developing, an unpacked add-on can sit in `pulse_app/addons/<id>/` instead.
