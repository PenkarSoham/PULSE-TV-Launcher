# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Chromium supervisor and a persistent Chrome DevTools Protocol client."""
import itertools
import json
import os
import shlex
import signal
import subprocess
import threading
import time
import urllib.request
from urllib.parse import urlparse

import websocket

from . import core
from .core import HOME_URL, REMOTE, WEB, log

DEBUG_PORT = int(os.environ.get("PULSE_CDP_PORT", "9222"))
TV_UA = ("Mozilla/5.0 (Web0S; Linux/SmartTV) AppleWebKit/537.36 (KHTML, like Gecko) "
         "Chrome/114.0.5735.289 Safari/537.36 WebAppManager")
LOGIN_HOSTS = ("accounts.google.com", "amazon.", "primevideo.", "netflix.com", "appleid.apple.com",
               "facebook.com", "zoom.us", "youtube.com")

KEYS = {  # name: (key, code, virtual key code, text)
    "up": ("ArrowUp", "ArrowUp", 38, ""), "down": ("ArrowDown", "ArrowDown", 40, ""),
    "left": ("ArrowLeft", "ArrowLeft", 37, ""), "right": ("ArrowRight", "ArrowRight", 39, ""),
    "ok": ("Enter", "Enter", 13, "\r"), "back": ("Escape", "Escape", 27, ""),
    "space": (" ", "Space", 32, " "), "backspace": ("Backspace", "Backspace", 8, ""),
    "tab": ("Tab", "Tab", 9, ""), "playpause": ("MediaPlayPause", "MediaPlayPause", 179, ""),
    "pageup": ("PageUp", "PageUp", 33, ""), "pagedown": ("PageDown", "PageDown", 34, ""),
}


def site(url):
    """A rough registrable domain, good enough for popup decisions."""
    parts = (urlparse(url).hostname or "").split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and len(parts[-2]) <= 3:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


class CDP:
    """One websocket to the browser, with a flattened session per page."""

    def __init__(self):
        self.ws = None
        self.ids = itertools.count(1)
        self.pending = {}
        self.lock = threading.RLock()
        self.pages = {}      # targetId -> info dict
        self.order = []      # targetIds, newest last
        self.connected = threading.Event()

    # -- connection --
    def connect(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{DEBUG_PORT}/json/version", timeout=2) as r:
            url = json.load(r)["webSocketDebuggerUrl"]
        # No Origin header, so Chromium needs no --remote-allow-origins.
        ws = websocket.create_connection(url, timeout=5, suppress_origin=True)
        ws.settimeout(None)
        with self.lock:
            self.ws = ws
            self.pages.clear()
            self.order.clear()
        core.spawn(self._reader, ws, name="cdp-reader")
        self.send("Target.setDiscoverTargets", {"discover": True})
        self.connected.set()

    def close(self):
        self.connected.clear()
        with self.lock:
            ws, self.ws = self.ws, None
        if ws:
            try:
                ws.close()
            except Exception:
                pass

    def _reader(self, ws):
        try:
            while True:
                msg = json.loads(ws.recv())
                if "id" in msg:
                    slot = self.pending.get(msg["id"])
                    if slot:
                        slot[1] = msg
                        slot[0].set()
                else:
                    self._event(msg.get("method"), msg.get("params", {}))
        except Exception as e:
            log.info("browser connection closed: %s", e)
        finally:
            if ws is self.ws:
                self.close()
            for slot in list(self.pending.values()):
                slot[0].set()

    def _event(self, method, params):
        if method in ("Target.targetCreated", "Target.targetInfoChanged"):
            t = params["targetInfo"]
            if t["type"] != "page" or t["url"].startswith(("devtools://", "chrome://omnibox")):
                return
            with self.lock:
                page = self.pages.get(t["targetId"])
                if not page:
                    page = self.pages[t["targetId"]] = {"session": None, "world": None, "opener": t.get("openerId")}
                    self.order.append(t["targetId"])
                page["url"], page["title"] = t["url"], t["title"]
            core.spawn(self._check_popup, t["targetId"], name="popup")
        elif method == "Target.targetDestroyed":
            with self.lock:
                self.pages.pop(params["targetId"], None)
                if params["targetId"] in self.order:
                    self.order.remove(params["targetId"])

    def _check_popup(self, target_id):
        """Close new tabs that jump to an unrelated site (ad redirects)."""
        page = self.pages.get(target_id)
        if not page or not page.get("opener"):
            return
        opener = self.pages.get(page["opener"])
        url = page.get("url", "")
        if not opener or not url.startswith("http"):
            return
        host = urlparse(url).hostname or ""
        if site(url) != site(opener["url"]) and not any(h in host for h in LOGIN_HOSTS):
            log.info("blocked popup to %s", host)
            self.send("Target.closeTarget", {"targetId": target_id}, wait=False)

    # -- messaging --
    def send(self, method, params=None, session=None, wait=True, timeout=5):
        ws = self.ws
        if not ws:
            return None
        msg_id = next(self.ids)
        msg = {"id": msg_id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        slot = [threading.Event(), None]
        if wait:
            self.pending[msg_id] = slot
        try:
            with self.lock:
                ws.send(json.dumps(msg))
            if not wait:
                return {}
            slot[0].wait(timeout)
        except Exception as e:
            log.info("cdp send failed: %s", e)
            return None
        finally:
            self.pending.pop(msg_id, None)
        reply = slot[1]
        if not reply or "error" in reply:
            if reply:
                log.debug("cdp %s: %s", method, reply["error"])
            return None
        return reply.get("result", {})

    # -- pages --
    def active(self):
        with self.lock:
            for target_id in reversed(self.order):
                page = self.pages.get(target_id)
                if page and not page.get("url", "").startswith("chrome"):
                    return target_id
            return self.order[-1] if self.order else None

    def session(self, target_id=None):
        target_id = target_id or self.active()
        page = self.pages.get(target_id)
        if not page:
            return None
        with self.lock:
            if page["session"]:
                return page["session"]
        result = self.send("Target.attachToTarget", {"targetId": target_id, "flatten": True})
        if not result:
            return None
        page["session"] = result["sessionId"]
        self.send("Page.enable", session=page["session"], wait=False)
        return page["session"]

    def url(self):
        page = self.pages.get(self.active())
        return page.get("url", "") if page else ""

    def evaluate(self, expression, isolated=False, gesture=False, timeout=5):
        """Run JS in the active page. isolated=True hides our objects from page scripts."""
        target = self.active()
        sid = self.session(target)
        if not sid:
            return None
        params = {"expression": expression, "returnByValue": True, "userGesture": gesture}
        if not isolated:
            r = self.send("Runtime.evaluate", params, sid, timeout=timeout)
            return (r or {}).get("result", {}).get("value")
        page = self.pages.get(target)
        for _ in range(2):
            if not page.get("world"):
                tree = self.send("Page.getFrameTree", session=sid)
                if not tree:
                    return None
                world = self.send("Page.createIsolatedWorld",
                                  {"frameId": tree["frameTree"]["frame"]["id"], "worldName": "pulse"}, sid)
                if not world:
                    return None
                page["world"] = world["executionContextId"]
            r = self.send("Runtime.evaluate", {**params, "contextId": page["world"]}, sid, timeout=timeout)
            if r is not None:
                return r.get("result", {}).get("value")
            page["world"] = None  # the page navigated; make a new context
        return None


class Browser:
    def __init__(self):
        self.cdp = CDP()
        self.process = None
        self.stop = threading.Event()
        self.keep_running = True
        self.on_ready = None
        self._overlay_js = None

    # -- lifecycle --
    def command(self):
        binary = core.which("chromium") or core.which("chromium-browser") or "chromium"
        cmd = [binary, "--kiosk", "--noerrdialogs", "--disable-infobars", "--no-first-run",
               "--disable-session-crashed-bubble", "--hide-crash-restore-bubble",
               "--autoplay-policy=no-user-gesture-required", "--overscroll-history-navigation=0",
               "--disable-features=Translate", f"--remote-debugging-port={DEBUG_PORT}"]
        profile_dir = os.environ.get("PULSE_BROWSER_PROFILE")
        if profile_dir:
            cmd.append(f"--user-data-dir={os.path.expanduser(profile_dir)}")
        cmd += shlex.split(os.environ.get("PULSE_CHROMIUM_FLAGS", ""))
        cmd.append(HOME_URL)
        return cmd

    def supervise(self, on_user_exit):
        """Keep Chromium running; give up only after a crash loop."""
        starts = []
        while not self.stop.is_set():
            now = time.time()
            starts = [s for s in starts if now - s < 120] + [now]
            if len(starts) > 5:
                log.error("Chromium keeps exiting; stopping PULSE")
                break
            try:
                self.process = subprocess.Popen(self.command(), env=core.gui_env(), start_new_session=True)
            except OSError as e:
                log.error("cannot start Chromium: %s", e)
                break
            self._connect_loop()
            self.process.wait()
            self.cdp.close()
            if not self.keep_running:
                break
            log.warning("Chromium exited (%s); restarting", self.process.returncode)
            self.stop.wait(2)
        on_user_exit()

    def _connect_loop(self):
        deadline = time.time() + 60
        while time.time() < deadline and self.process.poll() is None and not self.stop.is_set():
            try:
                self.cdp.connect()
                log.info("connected to Chromium")
                if self.on_ready:
                    core.spawn(self.on_ready, name="browser-ready")
                return
            except Exception:
                time.sleep(0.4)

    def watch_connection(self):
        """Reconnect if the websocket drops while Chromium is still alive."""
        while not self.stop.wait(3):
            if self.process and self.process.poll() is None and not self.cdp.connected.is_set():
                try:
                    self.cdp.connect()
                except Exception:
                    pass

    def shutdown(self, keep=False):
        self.keep_running = keep
        if not keep:
            self.stop.set()
        if self.process and self.process.poll() is None:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
                self.process.wait(5)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    # -- actions --
    @property
    def url(self):
        return self.cdp.url()

    def on_home(self):
        u = urlparse(self.url)
        return u.hostname in ("127.0.0.1", "localhost") and u.port == core.PORT and not u.path.startswith("/addon/")

    def navigate(self, url, tv_ua=False):
        target = self.cdp.active()
        sid = self.cdp.session(target)
        if not sid:
            return False
        # Close other tabs so that one app is on screen at a time.
        for other in [t for t in list(self.cdp.order) if t != target]:
            self.cdp.send("Target.closeTarget", {"targetId": other}, wait=False)
        self.cdp.send("Network.enable", session=sid, wait=False)
        self.cdp.send("Network.setUserAgentOverride", {"userAgent": TV_UA if tv_ua else ""}, sid)
        self.cdp.send("Target.activateTarget", {"targetId": target})
        return self.cdp.send("Page.navigate", {"url": url}, sid) is not None

    def home(self, fragment=""):
        if self.on_home():
            if fragment:
                self.cdp.evaluate(f"location.hash = {json.dumps(fragment)}")
            return True
        return self.navigate(HOME_URL + (f"#{fragment}" if fragment else ""))

    def key(self, name, kind="tap", repeat=False):
        sid = self.cdp.session()
        if not sid:
            return
        if name in KEYS:
            key, code, vk, text = KEYS[name]
        elif len(name) == 1:
            key, code, vk, text = name, "", ord(name.upper()), name
        else:
            return
        base = {"key": key, "code": code, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
        if kind in ("down", "tap"):
            down = {**base, "type": "keyDown" if text else "rawKeyDown", "autoRepeat": repeat}
            if text:
                down["text"] = text
            self.cdp.send("Input.dispatchKeyEvent", down, sid, wait=False)
        if kind in ("up", "tap"):
            self.cdp.send("Input.dispatchKeyEvent", {**base, "type": "keyUp"}, sid, wait=False)

    def type_text(self, text):
        sid = self.cdp.session()
        if sid:
            self.cdp.send("Input.insertText", {"text": text}, sid)

    def mouse(self, kind, x, y, dy=0):
        sid = self.cdp.session()
        if not sid:
            return
        if kind == "move":
            self.cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y}, sid, wait=False)
        elif kind == "click":
            for t in ("mousePressed", "mouseReleased"):
                self.cdp.send("Input.dispatchMouseEvent",
                              {"type": t, "x": x, "y": y, "button": "left", "clickCount": 1}, sid, wait=False)
        elif kind == "scroll":
            self.cdp.send("Input.dispatchMouseEvent",
                          {"type": "mouseWheel", "x": x, "y": y, "deltaX": 0, "deltaY": dy}, sid, wait=False)

    def viewport(self):
        v = self.cdp.evaluate("[innerWidth, innerHeight]")
        return tuple(v) if v else (1920, 1080)

    def overlay(self, method, *args):
        """Call a renderer in web/overlay.js inside an isolated world of any page."""
        call = f"globalThis.__pulse.{method}(...{json.dumps(list(args))})"
        result = self.cdp.evaluate(f"globalThis.__pulse ? {call} : '__load__'", isolated=True)
        if result != "__load__":
            return result
        # Sent once per page; later calls carry only the new state, which keeps the remote responsive.
        if self._overlay_js is None:
            fx_css = (WEB / "css" / "agentfx.css").read_text(encoding="utf-8")
            self._overlay_js = "\n".join([f"globalThis.__pulseFxCss = {json.dumps(fx_css)};"] + [
                f.read_text(encoding="utf-8") for f in (REMOTE / "icons.js", WEB / "overlay.js")])
        return self.cdp.evaluate(f"{self._overlay_js}\n{call}", isolated=True)

    def screenshot(self, quality=45):
        sid = self.cdp.session()
        if not sid:
            return None
        r = self.cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": quality}, sid, timeout=8)
        return r.get("data") if r else None

    def media(self, command, value=0):
        """Control the page's video element. Returns False if none is reachable."""
        js = """((cmd, val) => {
          const list = [...document.querySelectorAll('video')].filter(v => v.readyState > 0);
          const v = list.sort((a, b) => (b.videoWidth * b.videoHeight) - (a.videoWidth * a.videoHeight))[0];
          if (!v) return false;
          if (cmd === 'playpause') v.paused ? v.play() : v.pause();
          else if (cmd === 'play') v.play();
          else if (cmd === 'pause') v.pause();
          else if (cmd === 'seek' || cmd === 'seek_by') v.currentTime = Math.max(0, v.currentTime + val);
          else if (cmd === 'seek_to') v.currentTime = Math.max(0, val);
          else if (cmd === 'speed') v.playbackRate = val;
          return true;
        })(%s, %s)""" % (json.dumps(command), json.dumps(value))
        return bool(self.cdp.evaluate(js, gesture=True))

    def media_state(self):
        return self.cdp.evaluate("""(() => {
          const v = [...document.querySelectorAll('video')].find(v => v.readyState > 1 && v.duration > 0);
          const meta = navigator.mediaSession && navigator.mediaSession.metadata;
          return { url: location.href, title: (meta && meta.title) || document.title,
                   image: (meta && meta.artwork && meta.artwork.length) ? meta.artwork[meta.artwork.length-1].src : '',
                   playing: !!(v && !v.paused), muted: !!(v && v.muted),
                   position: v ? Math.floor(v.currentTime) : 0, speed: v ? v.playbackRate : 1,
                   duration: v && isFinite(v.duration) ? Math.floor(v.duration) : 0 };
        })()""")


browser = Browser()
