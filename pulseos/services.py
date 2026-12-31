# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Background jobs: watch history, timers, reminders, screensaver and update checks."""
import re
import time
from urllib.parse import urlparse

from . import actions, content, core, system, wallpapers
from .agent import agent
from .browser import browser
from .player import player
from .core import events, log
from .updates import updates

YOUTUBE_ID = re.compile(r"[?&#/]v=([\w-]{11})")


def identify(url):
    """Return (app id, stable key) for a page that plays something, else None."""
    u = urlparse(url)
    host = u.hostname or ""
    if not host or host in ("127.0.0.1", "localhost"):
        return None
    if host.endswith("youtube.com"):
        m = YOUTUBE_ID.search(url)
        return ("youtube", f"yt:{m.group(1)}") if m else None
    if "primevideo." in host or host.startswith("www.amazon."):
        m = re.search(r"/detail/([A-Z0-9]{8,})", u.path)
        return ("prime", f"prime:{m.group(1)}") if m else None
    if host.endswith("netflix.com"):
        m = re.search(r"/watch/(\d+)", u.path)
        return ("netflix", f"netflix:{m.group(1)}") if m else None
    app = next((a for a in core.visible_apps() if a.get("url") and (urlparse(a["url"]).hostname or "") == host), None)
    return (app["id"], f"{app['id']}:{u.path}") if app else None


def clean_title(title):
    title = re.sub(r"^(?:Watch |Prime Video: |Amazon\.[a-z.]+: )", "", title or "")
    return re.sub(r"\s*[-|–]\s*(?:YouTube(?: TV)?|Netflix|Prime Video|ZEE5|Sony ?LIV).*$", "", title).strip()


class History:
    def __init__(self):
        self.last = {}

    def record(self, media):
        found = identify(media["url"])
        if not found or not media["duration"] or media["duration"] < 60 or media["position"] < 5:
            return
        app, key = found
        previous = self.last.get(key)
        if previous and abs(previous - media["position"]) < 15:
            return
        self.last[key] = media["position"]
        title, image, url = clean_title(media["title"]), media["image"], media["url"]
        if app == "youtube":
            video = key[3:]
            url = f"https://www.youtube.com/tv#/watch?v={video}"
            image = f"https://i.ytimg.com/vi/{video}/hqdefault.jpg"
            info = content.fetch("https://www.youtube.com/oembed", {"url": f"https://www.youtube.com/watch?v={video}", "format": "json"}, ttl=864000)
            title = (info or {}).get("title") or title
        if title and title.lower() not in ("youtube", "netflix", "prime video"):
            core.add_continue({"key": key, "app": app, "title": title, "url": url, "image": image,
                               "position": media["position"], "duration": media["duration"]})
            events.push("history")


history = History()
status = {"playing": False, "title": "", "position": 0, "duration": 0}


seen = {"media": None}


def page_player():
    """The video of a web page (YouTube, a streaming site) in the form the phone's player page shows."""
    media = seen["media"]
    if not media or browser.on_home():
        return None
    return {**media, "title": clean_title(media["title"]) or "Video", "poster": media["image"]}


player.page = page_player


def monitor(stop):
    last_input = 0
    while not stop.wait(3):
        try:
            media = None
            if browser.cdp.connected.is_set() and not browser.on_home():
                media = browser.media_state()
            playing = bool(media and media["playing"])
            status.update(playing=playing, title=clean_title(media["title"]) if media else "",
                          position=media["position"] if media else 0, duration=media["duration"] if media else 0)
            seen.update(media=media if media and media["duration"] else None)
            if playing:
                history.record(media)
            s = core.settings.get()
            now = time.time()
            # CEC input does not reset X's idle timer, so do it here.
            if playing or actions.state["last_input"] != last_input:
                last_input = actions.state["last_input"]
                core.run(["xset", "s", "reset"], timeout=3, env=core.gui_env())
                if s["screen_off_minutes"] and not s["caffeine"]:
                    core.run(["xset", "dpms", "force", "on"], timeout=3, env=core.gui_env())
            if (s["screensaver"] and not s["caffeine"] and not playing and not actions.state["ambient"]
                    and browser.on_home() and now - actions.state["last_input"] > s["idle_minutes"] * 60):
                actions.state["ambient"] = True
                events.push("ambient", on=True)
            if actions.state["sleep_at"] and now >= actions.state["sleep_at"]:
                actions.state["sleep_at"] = 0
                actions.power("sleep")
            agent.due_reminders()
        except Exception:
            log.exception("monitor")


def update_checker(stop):
    wait = 15
    while not stop.wait(wait):
        wait = 12 * 3600
        try:
            if core.settings.get()["update_check"]:
                updates.check()
                updates.check_app()
                if updates.error:
                    wait = 900
            content.prune_cache()
            wallpapers.clear_casts(older_than=6 * 3600)   # a cast left on screen for hours
            system.configure_display()
        except Exception:
            log.exception("update check")
            wait = 900
