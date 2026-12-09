# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""High-level operations shared by the remote, the TV UI, the phone and the agent."""
import json
import threading
import time
from urllib.parse import quote, quote_plus, urlparse

from . import core, system
from .browser import browser
from .cec import bridge
from .core import events, log
from .integrity import guard

state = {"sleep_at": 0, "last_input": time.time(), "ambient": False}

SEARCH_URLS = {
    "youtube": "https://www.youtube.com/tv#/search?q={}",
    "prime": "https://www.primevideo.com/search/ref=atv_nb_sr?phrase={}",
    "netflix": "https://www.netflix.com/search?q={}",
    "google": "https://www.google.com/search?q={}",
}


def toast(text, title="PULSE", force=False):
    if core.settings.get()["dnd"] and not force:
        return
    events.push("toast", text=text, title=title)
    if not browser.on_home():
        browser.overlay("toast", title, text)


def touch():
    state["last_input"] = time.time()
    if state["ambient"]:
        state["ambient"] = False
        events.push("ambient", on=False)


def go_home(fragment=""):
    system.close_native()
    return browser.home(fragment)


def is_tv_url(url):
    u = urlparse(url)
    return bool(u.hostname) and u.hostname.endswith("youtube.com") and u.path.startswith("/tv")


def passes_keys(url):
    """True where the page draws its own D-pad interface: YouTube TV and add-ons with tv_ui."""
    from . import addons
    return is_tv_url(url) or addons.tv_ui_url(url)


def open_url(url):
    u = urlparse(url or "")
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    system.close_native()
    touch()
    return browser.navigate(url, tv_ua=is_tv_url(url))


def launch(app_id, url=None):
    app = next((a for a in core.visible_apps() if a["id"] == app_id), None)
    if not app:
        return False
    core.add_recent(app_id)
    touch()
    if app.get("type") == "native":
        return system.launch_native(app["desktop"])
    return open_url(url or app["url"])


def search(platform, query):
    template = SEARCH_URLS.get(platform)
    if not template or not query.strip():
        return False
    url = template.format(quote(query) if platform == "youtube" else quote_plus(query))
    if platform in ("youtube", "prime", "netflix"):
        return launch(platform, url) or open_url(url)
    return open_url(url)


def play_youtube(video_id, position=0):
    url = f"https://www.youtube.com/tv#/watch?v={quote(video_id)}"
    if position:
        url += f"&t={int(position)}"
    return launch("youtube", url) or open_url(url)


# Back inside an add-on: its pulseOnBack() hook, else a synthetic Escape that it may cancel, else leave to Home.
ADDON_BACK = """(() => {
  if (typeof window.pulseOnBack === 'function') { try { return !!window.pulseOnBack(); } catch (e) { return false; } }
  const e = new KeyboardEvent('keydown', {key: 'Escape', code: 'Escape', keyCode: 27, which: 27, bubbles: true, cancelable: true});
  return !document.dispatchEvent(e);
})()"""


def back():
    if system.native_running():
        return go_home()
    from . import addons
    if addons.addon_of_url(browser.url):
        if not browser.cdp.evaluate(ADDON_BACK):
            go_home()
        return True
    if browser.on_home() or is_tv_url(browser.url):
        browser.key("back")
    else:
        # Leave fullscreen first; otherwise go back a page, or home from an app's first page.
        browser.cdp.evaluate("""(() => {
          if (document.fullscreenElement) { document.exitFullscreen(); return; }
          if (history.length > 1) history.back(); else location.href = %r;
        })()""" % core.HOME_URL)
    return True


def _on_addon(addon_id):
    from . import addons
    return addons.addon_of_url(browser.url) == addon_id


def addon_search(addon_id, query, catalog=None):
    """Search inside an add-on: through the open page if it is showing, else by opening it with ?search=."""
    from . import addons
    if addon_id not in addons.loaded or addons.loaded[addon_id].get("error") or not (query or "").strip():
        return False
    if _on_addon(addon_id):
        q, c = json.dumps(query), json.dumps(catalog)
        if browser.cdp.evaluate(f"(() => {{ if (typeof window.pulseOpenSearch === 'function') {{ window.pulseOpenSearch({q}, {c}); return true; }}"
                                f" window.postMessage({{type: 'pulse:search', query: {q}, catalog: {c}}}, '*'); return true; }})()"):
            touch()
            return True
    url = addons.build_url(addon_id, search=query, catalog=catalog)
    return launch(addon_id, url) or open_url(url)


def addon_play(addon_id, target, catalog=None, episode=None, by_title=False):
    """Play inside an add-on by id or by title (the add-on searches first when by_title)."""
    from . import addons
    if addon_id not in addons.loaded or addons.loaded[addon_id].get("error") or not (target or "").strip():
        return False
    if _on_addon(addon_id):
        t, opts = json.dumps(target), json.dumps({"catalog": catalog, "episodeId": episode, "searchFirst": bool(by_title)})
        if browser.cdp.evaluate(f"(() => {{ if (typeof window.pulsePlayContent === 'function') {{ window.pulsePlayContent({t}, {opts}); return true; }}"
                                f" window.postMessage(Object.assign({{type: 'pulse:play', id: {t}}}, {opts}), '*'); return true; }})()"):
            touch()
            return True
    url = addons.build_url(addon_id, **({"play_query": target} if by_title else {"play": target, "episode": episode}), catalog=catalog)
    return launch(addon_id, url) or open_url(url)


def media(command, value=0):
    if browser.media(command, value):
        return True
    if browser.on_home():
        return False
    # The video may sit in a cross-origin frame that only accepts keys.
    browser.key({"playpause": "space", "play": "space", "pause": "space"}.get(command) or ("right" if value > 0 else "left"))
    return True


def volume(delta=None, level=None, mute=None):
    v = system.set_volume(level=level, delta=delta, mute=mute)
    events.push("volume", **v)
    if not browser.on_home():
        browser.overlay("volume", v["level"], v["muted"])
    return v


def sleep_timer(minutes):
    minutes = max(0, min(600, int(minutes)))
    state["sleep_at"] = time.time() + minutes * 60 if minutes else 0
    toast(f"Sleep timer set for {minutes} minutes" if minutes else "Sleep timer off", force=True)
    return state["sleep_at"]


def ambient(on=True):
    if on:
        go_home()
    state["ambient"] = on
    events.push("ambient", on=on)


def power(kind):
    """The only supported way to switch off; it records a clean shutdown."""
    if kind == "screen_off":
        system.screen(False)
        return True, ""
    if kind == "tv_off":
        return bridge.tv_power(False), ""
    if kind == "sleep":
        media("pause")
        bridge.tv_power(False)
        system.screen(False)
        return True, ""
    if kind == "exit":
        # Delayed so that the caller receives its reply before the server stops.
        threading.Timer(0.8, browser.shutdown).start()
        return True, ""
    if kind not in ("shutdown", "restart"):
        return False, "unknown action"
    toast("Shutting down" if kind == "shutdown" else "Restarting", force=True)
    guard.mark_clean()
    ok, err = system.power(kind)
    if not ok:
        guard.mark_running()
        toast(f"Could not {kind}: {err}", force=True)
        log.error("power action failed: %s", err)
    return ok, err
