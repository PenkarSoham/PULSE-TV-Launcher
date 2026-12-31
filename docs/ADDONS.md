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
  "pulse": {"min": "2.5.0", "max": "2.9"},
  "keep": ["config.json", "accounts/"],
  "app_tile": {"id": "demo_addon", "name": "Demo Add-on", "category": "media", "tv_ui": true}
}
```

`pulse` and `keep` are new in PULSE 2.5.0 and both are optional; they are explained in [Which PULSE versions an add-on supports](#which-pulse-versions-an-add-on-supports) and [Updating without losing settings](#updating-without-losing-settings).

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
the add-on's own files (deleted when the add-on is removed, and when it is updated, except what the manifest lists under `keep`). `core` offers
`PORT`, `HOME_URL`, `DATA`, `toast(text)`, `report_addon_watch(addon_id, item)` (an add-on can only report for its own id) and, since 2.5.0,
the PULSE version helpers described next. PULSE loads add-ons when it starts, so installing,
updating, removing or switching one off restarts PULSE. Keep `register()` fast: PULSE waits for it.

Add-on pages and APIs under `/addon/<id>/` are open to the TV itself; any other device must be paired (it needs the PULSE token).
An add-on that sets its own `X-Frame-Options` keeps it.

## Which PULSE versions an add-on supports

An add-on can ask which PULSE it is running on, and declare the range it was built and tested for.

**Declare the range** in `manifest.json`. Both ends are optional; a missing end means "no limit":

```json
"pulse": {"min": "2.5.0", "max": "2.9"}
```

A version is `major.minor.patch` (shorter is fine). `max` of `2.9` covers every `2.9.x`; `max` of `2.9.3` stops after exactly 2.9.3.

**What PULSE does with it**

| This PULSE is... | At install or update | When PULSE starts |
|---|---|---|
| inside the range | installs normally | loads normally |
| older than `min` | **refused**: "needs PULSE x or newer, update PULSE first" | loads, but Settings → Add-ons shows "Needs PULSE x or newer" |
| newer than `max` | installs after a warning on the TV ("may not work fully") | loads, Settings → Add-ons shows "Built for PULSE up to x" |

PULSE never blocks an add-on from loading, so the add-on can decide for itself how to degrade (below).

**Ask from the add-on.** The `core` object passed to `register()` has:

```python
core.PULSE_VERSION          # "2.5.0"  (also core.pulse_version)
core.PULSE_NAME             # "PULSE TV Launcher"
core.compatibility()        # {"status": "ok" | "pulse_too_old" | "pulse_too_new", "pulse_version": "2.5.0", "min": "2.5.0", "max": "2.9"}
core.is_compatible("2.6.0")             # True if the running PULSE is at least 2.6.0
core.is_compatible("2.5.0", "2.9")      # ... and at most 2.9.x
core.program_hash()         # SHA-256 of PULSE's own program files (pulseos/*.py)
```

Example: fall back when PULSE is older than a feature needs.

```python
def register(app, core=None, data_dir=None, url_prefix=None):
    fit = core.compatibility()
    if fit["status"] == "pulse_too_old":
        # Run without the feature that needs a newer PULSE, and say so on the TV.
        core.toast(f"Needs PULSE {fit['min']} or newer; some features are off")
        use_basic_mode = True
    elif fit["status"] == "pulse_too_new":
        core.toast("Built for an older PULSE; tell the author if something is broken")
    ...
```

**Checking that PULSE is genuine.** `core.program_hash()` lets an add-on compare the running program files with a hash the author
published for that PULSE release (together with `core.PULSE_VERSION`). This is a sanity check, not a security boundary: an add-on runs
inside PULSE with the same rights, so code that was changed on purpose could also change what it reports. Never rely on it to protect secrets.
To get the hash of a checkout, run `python3 -c "from pulseos.addons import AddonCore; print(AddonCore('x').program_hash())"` from the PULSE folder.

`python3 tools/addon_check.py` reports the declared range and which of the three cases applies to the PULSE it runs from.

## Updating without losing settings

Installing a **newer** version of an add-on replaces it: the old code and the add-on's data folder are deleted and the new version is
unpacked fresh. (Installing the same or an older version is refused.) To spare the user from setting the add-on up again, the **new**
version lists what must survive in `keep`:

```json
"keep": ["config.json", "accounts/", "db/library.sqlite"]
```

- Paths are relative to the add-on's data folder (`data_dir` in `register()`), written with `/`. A trailing `/` is optional; a folder keeps everything inside it.
- They are copied out before the old data is deleted and copied back after, unchanged. A path that does not exist is skipped.
- `code/` cannot be kept, absolute paths and `..` are rejected, and at most 40 paths are accepted.
- The list that counts is the one in the version being installed, so a new version can start keeping a file an older one did not declare.
- Everything not listed is deleted, so caches and temporary files never pile up. If a kept file's format changes, the new version must read the old one (or migrate it on first start).
- The Install screen on the TV tells the user what is kept ("Your settings and sign-ins stay (config.json, accounts/)").

## Removing an add-on

Remove deletes **everything** that belongs to the add-on, not just its code:

- the add-on folder, including its data folder and everything under `keep`;
- its tile on Home, its position, custom name and icon, its entry in recent apps, and its place in every profile's hidden or "other" list;
- its Continue Watching items in every profile;
- remote button mappings that open it;
- a file of it that was sent from the phone and is still waiting;
- the Python packages that **its install added** and that PULSE or another add-on does not also need (packages that were already on the TV box are never removed).

The one thing PULSE cannot clear is what the add-on's *web pages* stored in the browser (localStorage, cookies): the TV browser shares one
storage area for all of PULSE. Keep anything that must be forgotten in `data_dir` instead. Removing needs a restart of PULSE, as installing does.

## Confirmation pop-ups

After an add-on is installed or updated, PULSE shows a confirmation pop-up on the TV ("Demo Add-on updated to 1.1.0") with a **Restart now** button.
If it was installed from a terminal (`python -m pulseos.addons install`), the pop-up appears the next time PULSE starts. When PULSE itself has been
updated it shows "PULSE is now version x.y.z" once, with confetti. Add-on pop-ups have no confetti.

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

## Player info and remote control

PULSE 2.6.0 and newer. While something plays, the phone remote shows a **now playing** notch at the top. A web page with a `<video>` gets a
basic one automatically (title, time, speed). An add-on can describe its player fully and take the phone's commands.
Declare the capabilities `"player_info"` and `"player_control"` and set `"pulse": {"min": "2.6.0"}`.

### Reporting

Call `core.report_player(info)` from the add-on's Python every few seconds while something is loaded, and on every change.
PULSE forgets a player that is silent for 15 seconds. Call `core.clear_player()` when it closes. Your TV page has no access
to `core`, so it posts its state to a route of your own, as the demo's `/api/now` does.

```python
core.report_player({
    "title": "The Pilot", "kind": "episode", "show": "My Show", "season": 1, "episode": 1,
    "poster": "/addon/my_addon/poster/pilot.jpg",
    "position": 63.0, "duration": 1500.0, "playing": True,
    "speed": 1.0, "speeds": [0.5, 1, 1.5, 2],
    "audio": "en", "audios": [{"id": "en", "label": "English"}, {"id": "hi", "label": "Hindi"}],
    "quality": "1080p", "qualities": ["720p", "1080p"],
    "subtitles": "off", "subtitle_options": [{"id": "off", "label": "Off"}, {"id": "en", "label": "English"}],
})
```

| Field | Meaning |
|---|---|
| `title` | Required. The film, or the episode's own title. |
| `kind` | `movie`, `episode` or `video`. Without it: `episode` when `show` is given, otherwise `video`. |
| `show`, `season`, `episode` | For episodes. |
| `poster` | An address under your mount prefix, or `https://`. Anything else is dropped. |
| `position`, `duration`, `playing` | Seconds. PULSE counts the time on between reports. `duration` 0 means live. |
| `speed`, `speeds` | Current playback rate and the rates to offer. No `speeds`, no speed menu. |
| `audio`/`audios`, `quality`/`qualities`, `subtitles`/`subtitle_options` | The current id and the choices, as strings or `{"id", "label"}`. An empty list hides that menu. |

### Control

PULSE accepts only values you offered. The commands are:

| Command | Value |
|---|---|
| `play`, `pause`, `playpause` | none |
| `seek` | position in seconds |
| `seek_by` | seconds, negative to go back |
| `speed` | one of `speeds` |
| `audio`, `quality`, `subtitles` | one of the matching ids |

By default PULSE calls a function in your page, only while a page under your mount prefix is on screen:

```js
window.pulsePlayerControl = (command, value) => {
  if (command === 'pause') video.pause();
  else if (command === 'seek') video.currentTime = value;
  else return false;      // not supported: the phone is told so
  return true;
};
```

An add-on that does not play in the TV browser (its own player process, for example) returns a Python function instead:

```python
return {"app_tile": {...}, "control": lambda command, value: my_player.handle(command, value)}   # True if it was done
```

The demo add-on (`examples/addons/demo_addon`) shows all of this: `/api/now` in `addon.py`, and `tellPulse()` and
`pulsePlayerControl` in `static/app.js`. Its quality menu switches between real files; "Audio off" and the sample subtitle
lines stand in for separate tracks, which trailers do not have.

To try it: open the demo on the TV, play a film, then open the phone remote (or `http://<tv address>:5000/remote/`) and
tap the **now playing** notch at the top.

## Managing add-ons

Settings → Add-ons lists them; choose one to turn it off or remove it (removing deletes everything, see above). On the box:
`python -m pulseos.addons install|list|remove`. Installed add-ons live in `~/.local/share/pulse/addons/<id>/code`; their data is
`~/.local/share/pulse/addons/<id>/` (the code folder is inside it).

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
