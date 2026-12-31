# Demo Add-on

A complete example PULSE add-on to copy when making your own. It shows three open movie trailers from the Blender Foundation and has:

- a TV interface driven by the remote (`static/`, using PULSE's D-pad helper and `window.pulseOnBack`)
- search, for PULSE's Search screen and voice search (`search()` in `addon.py`, and the `/api/search` route)
- play by id or by title (`?play=<id>`, `?play_query=<title>`, `window.pulsePlayContent`)
- the phone remote's **now playing** screen: title, show and episode, time, speed, audio, quality and subtitles, with controls
  (`/api/now`, `core.report_player`, `window.pulsePlayerControl`)
- resume and Continue Watching (`/api/progress` and `core.report_addon_watch`)
- its own data folder (`progress.json`)

```sh
python3 tools/addon_check.py examples/addons/demo_addon     # health check
python3 tools/addon_pack.py examples/addons/demo_addon      # -> demo_addon-1.1.0.pulseaddon
python3 tools/addon_new.py my_movies "My Movies"            # start your own from this one
```

The full guide is [docs/ADDONS.md](../../../docs/ADDONS.md).

Videos and titles: *Big Buck Bunny*, *Sintel* and *Tears of Steel* are © Blender Foundation (blender.org), licensed CC BY 3.0, and are
streamed from download.blender.org. The add-on's own code is Apache-2.0, like PULSE.
