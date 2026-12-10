# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Turns remote presses (CEC or phone) into actions.

Handles the button mapper (1x / 2x / 3x press), hold-to-repeat, the air mouse,
spatial navigation on ordinary websites and the on-screen overlay menus.
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import actions, core, system
from .browser import browser
from .cec import bridge

DIRECTIONS = ("up", "down", "left", "right")
REPEATING = DIRECTIONS + ("volup", "voldown", "rewind", "forward")
TAP_WINDOW = 0.32

DEFAULT_MAP = {
    "home": {"1": "home", "2": "recents", "3": "panel"},
    "menu": {"1": "panel"}, "contents": {"1": "panel"}, "green": {"1": "panel"},
    "red": {"1": "search"}, "yellow": {"1": "recents"}, "blue": {"1": "airmouse_toggle"},
    "info": {"1": "panel"}, "eject": {"1": "keyboard"}, "guide": {"1": "inputs"},
}
ACTIONS = ["default", "none", "home", "back", "panel", "recents", "search", "inputs", "keyboard",
           "airmouse_toggle", "power_menu", "playpause", "mute", "volup", "voldown", "tv_off",
           "sleep_timer", "ambient", "agent", "settings"]
KEYBOARD_ROWS = ["1234567890", "qwertyuiop", "asdfghjkl@", "zxcvbnm,.-", "_/:?&=!#'+"]


class Overlay:
    """Menus drawn over any page. State lives here; the page only renders it.

    A view is a stack of groups. Each group has a style and a number of columns,
    which the remote walks row by row.
    """

    def __init__(self):
        self.view = None
        self.parent = None   # (view, focus) that Back returns to
        self.groups = []
        self.items = []
        self.rows = []       # item numbers, one list per visual row
        self.place = "drawer"
        self.focus = 0
        self.anchor = 0.5    # horizontal position kept while moving up and down
        self.title = ""
        self.sub = ""
        self.typed = ""
        self.status = {}

    @property
    def open(self):
        return self.view is not None

    def show(self, view, focus=None):
        builders = {"panel": self._panel, "recents": self._recents, "inputs": self._inputs,
                    "power": self._power, "keyboard": self._keyboard, "sleep": self._sleep,
                    "audio": self._audio}
        if not self.view:
            core.events.push("overlay", open=True)
        self.view, self.parent = view, None
        if view == "panel":
            self.status = self._read_status()
        self.focus = 0
        builders[view]()
        if focus is not None:
            self.focus = max(0, min(focus, len(self.items) - 1))
        self._remember_column()
        self.render()

    def close(self):
        self.view = None
        self.parent = None
        core.events.push("overlay", open=False)
        browser.overlay("close")

    def render(self):
        s = core.settings.get()
        browser.overlay("menu", {"view": self.view, "place": self.place, "title": self.title, "sub": self.sub,
                                 "groups": self.groups, "focus": self.focus,
                                 "dim": s["panel_background"] == "blur"})

    def _layout(self, title, sub, *groups, place="drawer"):
        """Each group is (style, columns, items)."""
        self.title, self.sub, self.place = title, sub, place
        self.groups, self.items, self.rows = [], [], []
        for style, cols, items in groups:
            first = len(self.items)
            self.groups.append({"style": style, "cols": cols, "items": items})
            self.items += items
            self.rows += [list(range(n, min(n + cols, len(self.items))))
                          for n in range(first, len(self.items), cols)]

    def _position(self):
        for number, row in enumerate(self.rows):
            if self.focus in row:
                return number, row.index(self.focus)
        return 0, 0

    def _remember_column(self):
        if self.rows:
            number, column = self._position()
            self.anchor = (column + 0.5) / len(self.rows[number])

    def _read_status(self):
        """Ask the system tools at the same time, so that the panel opens quickly."""
        readers = {"volume": system.volume, "wifi": system.wifi_status, "bluetooth": system.bluetooth_status,
                   "outputs": system.audio_outputs}
        with ThreadPoolExecutor(len(readers)) as pool:
            jobs = {name: pool.submit(reader) for name, reader in readers.items()}
            return {name: job.result() for name, job in jobs.items()}

    def _panel(self):
        from .widgets import weather_line
        v, wifi, bt = self.status["volume"], self.status["wifi"], self.status["bluetooth"]
        s, mem = core.settings.get(), system.memory()
        left = int((actions.state["sleep_at"] - time.time()) / 60) + 1 if actions.state["sleep_at"] else 0
        output = next((o["name"] for o in self.status["outputs"] if o["default"]), "")
        memory = f"{mem['used'] / 2**30:.1f} of {mem['total'] / 2**30:.1f} GB memory"
        self._layout(
            "Control Panel", " · ".join(filter(None, [weather_line(), memory])),
            ("shortcuts", 4, [
                {"id": "home", "icon": "home", "label": "Home"},
                {"id": "search", "icon": "search", "label": "Search"},
                {"id": "view:recents", "icon": "recents", "label": "Recents"},
                {"id": "settings", "icon": "settings", "label": "Settings"},
            ]),
            ("slider", 1, [
                {"id": "volume", "icon": "mute" if v["muted"] else "volume", "label": "Volume",
                 "level": 0 if v["muted"] else v["level"],
                 "sub": "N/A" if not v.get("available", True) else "Muted" if v["muted"] else f"{v['level']}%"},
            ]),
            ("tiles", 2, [
                {"id": "wifi", "icon": "wifi", "label": "Wi-Fi", "on": wifi["enabled"],
                 "sub": (wifi["ip"] or "On") if wifi["enabled"] else "Off"},
                {"id": "bluetooth", "icon": "bluetooth", "label": "Bluetooth", "on": bt["powered"],
                 "sub": "On" if bt["powered"] else "Off"},
                {"id": "dnd", "icon": "bell", "label": "Do not disturb", "on": s["dnd"],
                 "sub": "On" if s["dnd"] else "Off"},
                {"id": "air_toggle", "icon": "pointer", "label": "Air mouse", "on": s["navigation_mode"] == "air_mouse",
                 "sub": "On" if s["navigation_mode"] == "air_mouse" else "Off"},
            ]),
            ("list", 1, [
                {"id": "view:audio", "icon": "volume", "label": "Sound output", "sub": output, "more": True},
                {"id": "view:sleep", "icon": "timer", "label": "Sleep timer", "sub": f"{left} min" if left else "Off",
                 "more": True},
                {"id": "view:inputs", "icon": "inputs", "label": "TV inputs", "more": True},
                {"id": "view:keyboard", "icon": "keyboard", "label": "Keyboard", "more": True},
            ]),
            ("shortcuts", 3, [
                {"id": "ambient", "icon": "image", "label": "Ambient"},
                {"id": "mapper", "icon": "remote", "label": "Buttons"},
                {"id": "power_tile", "icon": "power", "label": "Power"},
            ]),
        )

    def _recents(self):
        p, mem = core.profile(), system.memory()
        apps = {a["id"]: a for a in core.visible_apps()}
        cards = [{"id": f"app:{i}", "label": apps[i]["name"], "color": apps[i].get("color", ""),
                  "letter": apps[i]["name"][:1].upper()} for i in p["recents"] if i in apps]
        self._layout("Recent apps",
                     f"{mem['used'] / 2**30:.1f} of {mem['total'] / 2**30:.1f} GB memory in use. "
                     "Press up on an app to remove it.",
                     ("cards", 4, cards),
                     ("footer", 1, [{"id": "close_all", "icon": "trash", "label": "Close all"}]), place="center")

    def _inputs(self):
        self._layout("TV inputs", "Switch the TV source over HDMI-CEC", ("list", 1, [
            {"id": f"input:{i['address']}", "icon": "monitor", "label": i["name"], "sub": i["port"],
             "on": i["current"]} for i in bridge.inputs() if not i["hidden"]]))

    def _audio(self):
        outputs = [{"id": f"sink:{s['id']}", "icon": "volume", "label": s["name"], "on": s["default"]}
                   for s in system.audio_outputs()]
        self._layout("Sound output", "" if outputs else "No outputs found",
                     ("list", 1, outputs or [{"id": "close", "icon": "close", "label": "Close"}]))

    def _power(self):
        self._layout("Power", "Switch off from here to avoid the disk check at the next start", ("list", 1, [
            {"id": "power:shutdown", "icon": "power", "label": "Shut down"},
            {"id": "power:restart", "icon": "restart", "label": "Restart"},
            {"id": "power:screen_off", "icon": "monitorOff", "label": "Screen off"},
            {"id": "power:tv_off", "icon": "moon", "label": "TV standby"},
            {"id": "power:exit", "icon": "exit", "label": "Exit to desktop"},
            {"id": "close", "icon": "close", "label": "Cancel"},
        ]))
        self.focus = 5

    def _sleep(self):
        self._layout("Sleep timer", "Pauses playback and puts the TV in standby", ("list", 1, [
            {"id": f"sleep:{m}", "icon": "timer", "label": f"{m} minutes" if m else "Off"}
            for m in (0, 15, 30, 45, 60, 90)]))

    def _keyboard(self):
        keys = [{"id": f"type:{c}", "label": c} for row in KEYBOARD_ROWS for c in row]
        extra = [{"id": "type: ", "icon": "space", "label": "Space"},
                 {"id": "kb:backspace", "icon": "backspace", "label": "Delete"},
                 {"id": "kb:enter", "icon": "enter", "label": "Enter"},
                 {"id": "close", "icon": "close", "label": "Close"}]
        self._layout("Keyboard", self.typed[-60:] or "Types into the focused field. Select a text box first.",
                     ("keys", 10, keys), ("shortcuts", 4, extra), place="bottom")

    def key(self, name):
        if name == "back":
            return self._back()
        if not self.items:
            return
        number, column = self._position()
        if self.view == "recents" and name == "up" and number == 0:
            return self._remove_recent()
        if name in ("left", "right"):
            step = 1 if name == "right" else -1
            if self.items[self.focus]["id"] == "volume":
                return self._change_volume(delta=5 * step)
            column = max(0, min(len(self.rows[number]) - 1, column + step))
            self.focus = self.rows[number][column]
            self._remember_column()
        elif name in ("up", "down"):
            number = max(0, min(len(self.rows) - 1, number + (1 if name == "down" else -1)))
            row = self.rows[number]
            self.focus = row[min(len(row) - 1, int(self.anchor * len(row)))]
        elif name == "ok":
            return self.select(self.items[self.focus]["id"])
        else:
            return
        self.render()

    def _back(self):
        if not self.parent:
            return self.close()
        view, focus = self.parent
        self.show(view, focus)

    def _change_volume(self, delta=None, mute=None):
        self.status["volume"] = system.set_volume(delta=delta, mute=mute)
        self._panel()
        self.render()

    def _remove_recent(self):
        item = self.items[self.focus]["id"]
        if item.startswith("app:"):
            app_id = item[4:]
            core.profiles.edit(lambda d: core.active_profile(d)["recents"].remove(app_id))
            parent = self.parent
            self.show("recents", self.focus)
            self.parent = parent

    def select(self, item):
        kind, _, arg = item.partition(":")
        if kind == "view":
            parent = (self.view, self.focus)
            self.show(arg)
            self.parent = parent
            return
        if kind == "type":
            browser.type_text(arg)
            self.typed += arg
            self._keyboard()
            return self.render()
        if kind == "kb":
            if arg == "backspace":
                self.typed = self.typed[:-1]
                browser.key("backspace")
                self._keyboard()
                return self.render()
            self.typed = ""
            self.close()
            return browser.key("ok")
        if item == "volume":
            return self._change_volume(mute="toggle")
        if item in ("wifi", "bluetooth", "dnd", "air_toggle"):
            if item == "wifi":
                status = system.wifi_status()
                wired = any(c["type"] != "802-11-wireless" for c in status["connections"])
                if status["enabled"] and not wired:
                    return actions.toast("Wi-Fi is your only connection, so it stays on", force=True)
                system.wifi_radio(not status["enabled"])
            elif item == "bluetooth":
                system.bluetooth_power(not system.bluetooth_status()["powered"])
            elif item == "dnd":
                core.settings.update({"dnd": not core.settings.get()["dnd"]})
            else:
                perform("airmouse_toggle")
            return self.show("panel", self.focus)
        if item == "power_tile":
            choice = core.settings.get()["power_action"]
            if choice == "menu":
                return self.select("view:power")
        self.close()
        if kind == "sink":
            system.set_audio_output(arg)
        elif kind == "input":
            bridge.switch_input(arg)
        elif kind == "sleep":
            actions.sleep_timer(int(arg))
        elif kind == "power":
            actions.power(arg)
        elif kind == "app":
            actions.launch(arg)
        elif item == "close_all":
            core.profiles.edit(lambda d: core.active_profile(d).__setitem__("recents", []))
            actions.go_home()
        elif item == "power_tile":
            actions.power(core.settings.get()["power_action"])
        elif item != "close":
            perform(item)


overlay = Overlay()


def perform(action):
    """Run a named action from the mapper, panel, phone or agent."""
    if action == "home":
        if overlay.open:
            overlay.close()
        actions.go_home("home")
    elif action in ("panel", "recents", "inputs", "keyboard"):
        if overlay.view == action:
            overlay.close()
        else:
            overlay.show(action)
    elif action == "power_menu":
        overlay.show("power")
    elif action in ("search", "settings", "agent"):
        actions.go_home(action)
    elif action == "mapper":
        actions.go_home("settings/remote")
    elif action == "back":
        actions.back()
    elif action == "playpause":
        actions.media("playpause")
    elif action == "mute":
        actions.volume(mute="toggle")
    elif action in ("volup", "voldown"):
        actions.volume(delta=5 if action == "volup" else -5)
    elif action == "tv_off":
        actions.power("tv_off")
    elif action == "sleep_timer":
        overlay.show("sleep")
    elif action == "ambient":
        actions.ambient()
    elif action == "airmouse_toggle":
        new = "spatial" if core.settings.get()["navigation_mode"] == "air_mouse" else "air_mouse"
        core.settings.update({"navigation_mode": new})
        mouse.hide()
        actions.toast("Air mouse on" if new == "air_mouse" else "Spatial navigation on", force=True)
    elif action.startswith("app:"):
        actions.launch(action[4:])
    elif action.startswith("key:"):
        browser.key(action[4:])
    else:
        return False
    return True


class AirMouse:
    """A cursor moved with the arrow keys on sites built for a mouse.

    Moving never waits for the page: the mouse event is sent without waiting, and a worker thread draws the cursor
    and refreshes the page size, always with the newest position (a slow page cannot queue up key presses).
    Holding a direction speeds the cursor up smoothly; pushing against the top or bottom edge scrolls gently.
    The cursor hides after IDLE_HIDE seconds without moving and comes back where it was on the next press."""
    EDGE = 4
    IDLE_HIDE = 15
    MAX_BOOST = 2.5            # times air_speed after holding about 1.3 s
    SCROLL_EVERY = 0.12        # seconds between wheel steps at an edge
    SCROLL_STEP = (35, 110)    # pixels per wheel step: slow at first, faster the longer the cursor stays at the edge
    SCROLL_RAMP = 1.5          # seconds to reach full scroll speed

    def __init__(self):
        self.x, self.y = 960, 540
        self.shown = False
        self.size, self.size_url, self.size_at = (1920, 1080), "", 0.0
        self.held_since = 0.0
        self.last_scroll = 0.0
        self.edge_since = 0.0
        self.want = None           # newest cursor state for the worker: (x, y, clicked) or None to hide
        self.wake = threading.Event()
        self.lock = threading.Lock()
        self.worker = None

    def allowed(self):
        if core.settings.get()["navigation_mode"] != "air_mouse":
            return False
        url = browser.url
        return url.startswith("http") and not browser.on_home() and not actions.passes_keys(url)

    def speed(self, phase):
        now = time.time()
        if phase == "down" or not self.held_since:
            self.held_since = now
        boost = min(self.MAX_BOOST, 1 + (now - self.held_since) * 1.2)
        return core.settings.get()["air_speed"] * boost

    def release(self):
        self.held_since = self.edge_since = 0.0

    def move(self, dx, dy, step=1):
        """Move by (dx, dy) * step pixels: directions times speed for the remote, plain pixels for the phone touchpad."""
        w, h = self.size
        nx, ny = self.x + dx * step, self.y + dy * step
        self.x, self.y = max(self.EDGE, min(w - self.EDGE, nx)), max(self.EDGE, min(h - self.EDGE, ny))
        over = ny - self.y
        if not over:
            self.edge_since = 0.0
        else:
            now = time.time()
            self.edge_since = self.edge_since or now
            if now - self.last_scroll >= self.SCROLL_EVERY:
                self.last_scroll = now
                low, high = self.SCROLL_STEP
                amount = round(low + (high - low) * min(1.0, (now - self.edge_since) / self.SCROLL_RAMP))
                browser.mouse("scroll", self.x, self.y, dy=amount if over > 0 else -amount)
        browser.mouse("move", self.x, self.y)
        self.show()

    def click(self):
        browser.mouse("move", self.x, self.y)
        browser.mouse("click", self.x, self.y)
        self.show(True)

    def show(self, clicked=False):
        self.shown = True            # before waking the worker, so that it times the idle hide
        self._draw((self.x, self.y, clicked))

    def hide(self):
        if self.shown:
            self.shown = False
            self._draw(None)

    def _draw(self, state):
        with self.lock:
            self.want = ("cursor", state)
            if self.worker is None:
                self.worker = True
                core.spawn(self._work, name="air-cursor")
        self.wake.set()

    def _work(self):
        while True:
            woke = self.wake.wait(self.IDLE_HIDE if self.shown else None)
            self.wake.clear()
            with self.lock:
                job, self.want = self.want, None
                if not woke and job is None and self.shown:
                    job, self.shown = ("cursor", None), False     # idle: hide until the next move
            if job is None:
                continue
            state = job[1]
            try:
                browser.overlay("cursor", *(state if state else (None,)))
                now = time.time()
                if state and (browser.url != self.size_url or now - self.size_at > 3):
                    self.size_url, self.size_at = browser.url, now
                    self.size = browser.viewport()
                    self.x, self.y = min(self.x, self.size[0] - self.EDGE), min(self.y, self.size[1] - self.EDGE)
            except Exception:
                core.log.exception("air mouse cursor")


mouse = AirMouse()


class Router:
    def __init__(self):
        self.lock = threading.RLock()
        self.held = None       # (name, stop event)
        self.last_frame = 0
        self.taps = {}         # name -> [count, timer]
        self.capture = None    # set while the mapper waits for a button

    def mapping(self, name):
        custom = core.settings.get()["button_map"].get(name, {})
        merged = {**DEFAULT_MAP.get(name, {}), **custom}
        return {k: v for k, v in merged.items() if v and v != "default"}

    def cec_key(self, name, code, pressed):
        with self.lock:
            if pressed:
                now = time.time()
                recent, self.last_frame = now - self.last_frame < 0.6, now
                if recent and self.held and self.held[0] == name:
                    return  # CEC repeats while held; PULSE generates its own repeats.
                self.release()
                actions.touch()
                if self.capture is not None:
                    self.capture.update(key=name, code=code)
                    self.capture = None
                    core.events.push("captured", key=name, code=code)
                    return
                stop = threading.Event()
                self.held = (name, stop)
                self._dispatch(name, "down")
                core.spawn(self._repeat, name, stop, name="repeat")
            elif self.held and self.held[0] == name:
                self.release()

    def release(self):
        if self.held:
            name, stop = self.held
            self.held = None
            stop.set()
            self._dispatch(name, "up")

    def _repeat(self, name, stop):
        s = core.settings.get()
        delay, interval = s["repeat_delay"] / 1000, s["repeat_interval"] / 1000
        if s["volume_mode"] == "single" and name.startswith("vol"):
            return
        if s["volume_mode"] == "slow" and name.startswith("vol"):
            delay, interval = delay * 1.6, interval * 2
        start = time.time()
        wait = delay
        while not stop.wait(wait):
            if time.time() - start > 4:      # the release frame was lost
                with self.lock:
                    if self.held and self.held[1] is stop:
                        self.release()
                return
            if name in REPEATING:
                with self.lock:
                    if not stop.is_set():
                        self._dispatch(name, "repeat")
            wait = interval

    def press(self, name):
        """A finger went down on a phone button. It stays pressed, like a TV remote's, until let_go(name), so that
        holding OK is a long press. If the release never arrives (the phone lost its connection) it ends by itself."""
        with self.lock:
            self.release()
            actions.touch()
            stop = threading.Event()
            self.held = (name, stop)
            self._dispatch(name, "down")
            core.spawn(self._repeat, name, stop, name="repeat")

    def let_go(self, name):
        with self.lock:
            if self.held and self.held[0] == name:
                self.release()

    def tap(self, name):
        """A complete press from the phone remote."""
        with self.lock:
            actions.touch()
            self._dispatch(name, "down")
            self._dispatch(name, "up")

    def _dispatch(self, name, phase):
        mapping = self.mapping(name)
        if mapping:
            if phase == "down":
                self._multi_tap(name, mapping)
            return
        if overlay.open:
            if phase in ("down", "repeat"):
                overlay.key("ok" if name in ("play", "playpause") else name)
            return
        if name in ("volup", "voldown", "mute"):
            if phase != "up":
                perform(name)
            return
        if name == "power":
            if phase == "down":
                perform("power_menu")
            return
        if name in ("play", "pause", "playpause", "stop"):
            if phase == "down":
                actions.media("pause" if name == "stop" else name)
            return
        if name in ("rewind", "forward"):
            if phase != "up":
                actions.media("seek", 10 if name == "forward" else -10)
            return
        if name == "back":
            if phase == "down":
                actions.back()
            return
        if name in ("channelup", "channeldown"):
            if phase == "down":
                browser.key("pageup" if name == "channelup" else "pagedown")
            return
        self._navigate(name, phase)

    def _navigate(self, name, phase):
        if system.native_running():
            return
        if mouse.allowed():
            if phase == "up":
                mouse.release()
                return
            if name in DIRECTIONS:
                dx, dy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[name]
                mouse.move(dx, dy, mouse.speed(phase))
            elif name == "ok" and phase == "down":
                mouse.click()
            return
        mouse.hide()
        if name in DIRECTIONS and not browser.on_home() and not actions.passes_keys(browser.url):
            # Ordinary websites do not understand arrows; move focus for them.
            if phase != "up" and browser.overlay("spatial", name) is True:
                return
        if name in DIRECTIONS or name == "ok" or name.isdigit():
            browser.key(name, "up" if phase == "up" else "down", repeat=phase == "repeat")

    def _multi_tap(self, name, mapping):
        entry = self.taps.get(name) or [0, None]
        if entry[1]:
            entry[1].cancel()
        entry[0] += 1
        highest = max(int(k) for k in mapping)

        def fire():
            with self.lock:
                count = self.taps.pop(name, [0])[0]
                if count:
                    action = mapping.get(str(count)) or mapping.get(str(highest))
                    if action and action != "none":
                        perform(action)

        self.taps[name] = entry
        if entry[0] >= highest:
            fire()
        else:
            entry[1] = threading.Timer(TAP_WINDOW, fire)
            entry[1].daemon = True
            entry[1].start()


router = Router()
bridge.on_key = router.cec_key
bridge.on_standby = lambda: actions.media("pause")
