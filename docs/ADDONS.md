# Making PULSE add-ons

An add-on is a small Python web app packed into a `.pulseaddon` file (a ZIP). PULSE mounts it under `/addon/<id>/`, puts a tile on Home,
searches inside it from its own Search screen and by voice, plays its titles, and shows what it reports in Continue Watching.
PULSE core never contains add-on specific code: everything below is a contract any add-on can follow.

> **An add-on runs as Python code with PULSE's own rights.** There is no sandbox. Installing is confirmed on the TV, shows what the add-on
> asks for, and only add-ons from people you trust should be installed.

A complete, working example is in [`examples/addons/demo_addon`](../examples/addons/demo_addon): three Blender open movies with search, play,
resume, Continue Watching and a TV remote interface. Copy it to start.

## Quick start

```sh
python3 tools/addon_new.py my_movies "My Movies"     # creates addons/my_movies/ from the demo add-on
#   edit addons/my_movies/catalog.json, addon.py and static/
python3 tools/addon_check.py addons/my_movies        # is it healthy?
./run.sh                                             # PULSE loads addons/<id>/ itself: try it on the TV
python3 tools/addon_pack.py addons/my_movies         # -> my_movies-0.1.0.pulseaddon, ready to share
```

## The workflow

| Step | What to do |
|---|---|
| 1. Create | `tools/addon_new.py <id> "<Name>"` copies the demo add-on with your id. Or copy `examples/addons/demo_addon` by hand and change `id`, `mount_prefix` and `data_subdir` in its manifest. |
| 2. Develop | Keep the folder in `addons/<id>/` inside your PULSE folder (it is not part of git). PULSE loads add-ons from there when it starts, no packing needed. Edit, restart PULSE, try it with the remote. Open `http://<tv>:5000/addon/<id>/` in a desktop browser for quick changes. |
| 3. Check | `tools/addon_check.py addons/<id>` loads the add-on the way PULSE does, in a throwaway copy, and tests the manifest, requirements, `register()`, the home page, the icon, remote support, the search contract and play addresses. Exit status 0 means healthy. `--json` for CI, `--query <words>` to search for something your catalogue has. |
| 4. Pack | `tools/addon_pack.py addons/<id>` runs the check, leaves out caches (`__pycache__`, `.git`, `.venv`, ...) and writes `<id>-<version>.pulseaddon`. The same folder always gives a byte-identical file; the SHA-256 is printed so you can publish it. |
| 5. Install | On the TV: **Settings → Add-ons → Install from a file** finds packages in Downloads and on USB sticks. From the phone app: **Send an add-on to the TV**. On the box itself: `python -m pulseos.addons install my_movies-0.1.0.pulseaddon`. The TV always asks before installing, then restarts PULSE. |
| 6. Update | Raise `version` in `manifest.json`, pack and install the new file. PULSE sees the same id with a higher version and offers **Update**: the old add-on **and all of its data** (sign-ins, history, settings in its data folder) are deleted and a fresh copy is installed. Nothing is carried over, so a new version never trips on an old one's files. The same or a lower version is refused. |

Versions are compared number by number (`1.10.0` is newer than `1.9.3`), so use `major.minor.patch`.

## Files

```
manifest.json      required
addon.py           entry point (any .py name, set in the manifest)
requirements.txt   optional, plain package names only
static/ ...        anything else the add-on needs
```

### manifest.json

```json
{
  "id": "demo_addon",
  "name": "Demo Add-on",
  "version": "1.0.0",
  "description": "Shown when someone installs it.",
  "author": "You",
  "entrypoint": "addon.py",
  "mount_prefix": "/addon/demo_addon",
  "data_subdir": "addons/demo_addon",
  "tv_ui": true,
  "capabilities": ["tv_dpad", "continue_watching", "direct_search", "direct_play"],
  "routes": {"search": "/api/search"},
  "app_tile": {"id": "demo_addon", "name": "Demo Add-on", "category": "media", "tv_ui": true}
}
```

Rules PULSE enforces: `id` is 2-40 lowercase letters, digits, `-` or `_`, starting with a letter; `mount_prefix` must be `/addon/<id>`;
`data_subdir` must be `addons/<id>`; the entry point must be a `.py` file inside the add-on; `routes.search` is a path starting with `/`
(default `/api/search`); the ZIP may not contain links or paths that leave its folder, more than 2000 files, or more than 150 MB unpacked.
`requirements.txt` lines must be plain `name` or `name>=1.0` (no URLs, paths, options or markers), and are installed with
`pip --only-binary :all:` so that no `setup.py` runs.

| Capability | Meaning |
|---|---|
| `tv_dpad` | the page has its own remote interface (use with `"tv_ui": true`) |
| `continue_watching` | it reports what is watched with `core.report_addon_watch` |
| `direct_search` | PULSE's Search screen and voice search look inside it (see the search contract) |
| `direct_play` | PULSE can start a title in it by id or by name |

## Entry point

```python
def register(app, core=None, data_dir=None, url_prefix=None):
    app.register_blueprint(my_blueprint, url_prefix=url_prefix)
    return {"app_tile": {"icon": f"{url_prefix}/static/icon.svg"},
            "search": my_search}          # optional, see below
```

`register_addon(context)` with a dict `{"app", "core", "data_dir", "url_prefix"}` is accepted instead. `data_dir` is a persistent folder for
the add-on's own files (deleted when the add-on is removed or updated). `core` offers only `PORT`, `HOME_URL`, `DATA`, `toast(text)` and
`report_addon_watch(addon_id, item)`, and an add-on can only report for its own id. PULSE loads add-ons when it starts, so installing,
updating, removing or switching one off restarts PULSE. Keep `register()` fast: PULSE waits for it.

Add-on pages and APIs under `/addon/<id>/` are open to the TV itself; any other device must be paired (it needs the PULSE token).
An add-on that sets its own `X-Frame-Options` keeps it.

## Search contract

With the `direct_search` capability, PULSE's Search screen gets a **Search in** chip for the add-on and a row of its results, and the
add-on is offered under **Search inside**. PULSE asks in one of two ways:

1. **A Python hook** (preferred, fastest): `register()` returns `"search": fn` and PULSE calls `fn(query, catalog=None, base_url=None)`.
2. **HTTP**: otherwise PULSE calls `GET <mount_prefix><routes.search>?q=<query>&catalog=<catalog>` from the TV itself.

Both return the same JSON (the hook returns it as a dict):

```json
{
  "ok": true,
  "results": [
    {
      "id": "sintel", "title": "Sintel", "type": "movie", "catalog": "main",
      "year": "2010", "rating": "7.4", "desc": "A lonely young woman...",
      "poster": "/addon/demo_addon/poster/sintel.svg", "backdrop": "",
      "url": "http://127.0.0.1:5000/addon/demo_addon/?play=sintel&catalog=main"
    }
  ]
}
```

- `id` and `title` are required; `type` is `movie` or `series`; `desc`/`overview`, `year`, `rating`, `poster`, `backdrop`, `provider` are optional.
- `url` (or `play_url`) is what PULSE opens when the title is chosen. It must be an address of this add-on (absolute, or a path starting
  with the add-on's prefix). Anything else, or no url, is replaced by `/addon/<id>/?play=<id>&catalog=<catalog>`.
- At most 24 results are shown. PULSE gives up after 15 seconds, so answer quickly (cache your catalogue).
- Answer `400` when `q` is missing. Never crash: an error is shown in the add-on's own row and the rest of Search keeps working.

**Sign-ins.** If the add-on needs the user to sign in first, answer `401`, or `200` with `auth_required`:

```json
{"ok": false, "auth_required": true, "error": "Your session has expired", "auth_url": "/addon/my_movies/login"}
```

PULSE then shows **Verify <add-on> session**, which opens `auth_url` (default: the add-on's home page).

PULSE's own API exposes the same search, for the phone app and scripts: `GET /api/addons/<id>/search?q=<query>&catalog=<catalog>`
returns `{ok, addon_id, addon_name, query, results: [...], search_url}` where every result also has `addon_id` and
`links: [{app, label: "Play on <name>", available: true, url}]`; unknown or unsearchable add-ons give `404`.

## Play addresses

PULSE opens these addresses, or calls the page functions if the add-on is already open:

| Action | Address | Page function |
|---|---|---|
| Search | `/addon/<id>/?search=<q>&catalog=<c>` | `window.pulseOpenSearch(q, catalog)` or `postMessage({type: "pulse:search", query, catalog})` |
| Play by id | `/addon/<id>/?play=<id>&catalog=<c>&ep=<episode>` | `window.pulsePlayContent(id, {catalog, episodeId})` |
| Play by title | `/addon/<id>/?play_query=<title>&catalog=<c>` | `window.pulsePlayContent(title, {catalog, searchFirst: true})` |

With `direct_search` / `direct_play`, "search for bunny in Demo Add-on" and "play Sintel on Demo Add-on" also work by voice, and the AI agent
gets matching tools.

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

Keep TV pages light: the Raspberry Pi draws at 1080p, so animate only `transform`, `opacity` and colours (no `filter` or `backdrop-filter`).

## Continue Watching

```python
core.report_addon_watch("demo_addon", {
    "id": "sintel", "title": "Sintel", "type": "movie", "poster": "http://127.0.0.1:5000/addon/demo_addon/poster/sintel.svg",
    "position": 20.5, "duration": 52, "catalog": "main",
    "url": "http://127.0.0.1:5000/addon/demo_addon/?play=sintel&catalog=main"})
```

Items are stored under `addon:<id>:<item id>` (so a repeat replaces the old one), newest first. `position` and `duration` are seconds.
Choosing an item on Home opens its `url`, so make that address resume playback. Only `http(s)` addresses are kept.
Report every few seconds while playing, not on every frame.

## Managing add-ons

Settings → Add-ons lists them; choose one to turn it off or remove it. On the box: `python -m pulseos.addons install|list|remove`.
Installed add-ons live in `~/.local/share/pulse/addons/<id>/code`; their data is `~/.local/share/pulse/addons/<id>/`.

## Checking add-ons in CI

An add-on in its own GitHub repository can be checked and packed on every push:

```yaml
name: Add-on
on: [push, pull_request]
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: {path: addon}
      - uses: actions/checkout@v4
        with: {repository: PenkarSoham/PULSE-TV-Launcher, path: pulse}
      - uses: actions/setup-python@v5
        with: {python-version: "3.13"}
      - run: pip install -r pulse/requirements.txt -r addon/requirements.txt
      - run: python pulse/tools/addon_check.py addon
      - run: python pulse/tools/addon_pack.py addon -o dist
      - uses: actions/upload-artifact@v4
        with: {name: pulseaddon, path: dist/*.pulseaddon}
```
