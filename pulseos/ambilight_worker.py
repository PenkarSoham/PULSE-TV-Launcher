# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""TV backlight sync: read the picture, pick a colour for each LED, send it over UDP.

PULSE runs this as a separate low-priority process (see ambilight.py): the settings arrive
as one JSON line on stdin, further lines are commands, status leaves as JSON lines on stdout,
and the end of stdin means "disconnect and exit".

It can also be run by hand to check an ESP32 board:
    ESP_TV_TOKEN=... python -m pulseos.ambilight_worker --test --seconds 20 --host esp32-tv.local
"""
import argparse
import ctypes
import ctypes.util
import http.client
import json
import os
import queue
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import numpy as np

SAMPLE_WIDTH = 240          # the picture is reduced to about this width before any work is done on it
LIT = 24                    # a pixel brighter than this is picture; limited-range black is 16
DARK_LINE = 0.25            # a line with less lit than this is black (subtitles in a bar stay below it)
BAR_LIMIT = 0.25            # never look further than this into the picture for black bars
BAR_SETTLE = 0.6            # seconds a wider bar must persist before the sample zone moves inwards
TAU = {"off": 0.0, "low": 0.05, "medium": 0.11, "high": 0.28}
EXIT_FATAL = 2              # wrong token or bad settings: starting again would not help
DEFAULTS = {"output": "wled", "host": "wled.local", "port": 0, "source": "screen", "video_device": "/dev/video0",
            "listen_port": 19446, "leds_top": 49, "leds_right": 25, "leds_bottom": 49, "leds_left": 25,
            "start": "top_left", "direction": "cw", "bottom_gap": 0, "color_order": "rgb", "depth": 10,
            "black_bars": True, "brightness": 100, "saturation": 120, "gamma": 22, "smooth": "medium", "fps": 25}


class Fatal(Exception):
    """A problem that retrying cannot fix."""


# ---------- black bars ----------

def bar_size(lit, limit):
    """Number of black lines from the start of a 2-D lit mask, or None if all `limit` lines are black."""
    for i in range(min(limit, lit.shape[0])):
        if lit[i].mean() >= DARK_LINE:
            return i
    return None


class Bars:
    """Where the picture really starts on each side (top, right, bottom, left).

    Content appearing inside a bar is followed at once. Moving inwards waits, so that one dark
    moment does not make the lights jump. A side that is black all the way to the limit is a
    dark scene, not a bar: it keeps what it had.
    """

    def __init__(self, enabled=True):
        self.enabled = enabled
        self.held = [0, 0, 0, 0]
        self.pending = [None, None, None, None]     # (since, smallest size seen)

    def update(self, frame, now):
        if not self.enabled:
            return 0, 0, 0, 0
        h, w = frame.shape[:2]
        lit = frame.max(axis=2) > LIT
        rows, cols = int(h * BAR_LIMIT), int(w * BAR_LIMIT)
        top = self._settle(0, bar_size(lit, rows), now)
        bottom = self._settle(2, bar_size(lit[::-1], rows), now)
        # Columns are judged inside the rows that hold picture, or letterbox bars would dilute them.
        side = lit[top:h - bottom].T
        right = self._settle(1, bar_size(side[::-1], cols), now)
        left = self._settle(3, bar_size(side, cols), now)
        return top, right, bottom, left

    def _settle(self, i, size, now):
        if size is None:
            self.pending[i] = None
        elif size <= self.held[i]:
            self.held[i], self.pending[i] = size, None
        else:
            since, least = self.pending[i] or (now, size)
            self.pending[i] = (since, min(least, size))
            if now - since >= BAR_SETTLE:
                self.held[i], self.pending[i] = self.pending[i][1], None
        return self.held[i]


# ---------- LED layout ----------

def led_total(cfg):
    return cfg["leds_top"] + cfg["leds_right"] + cfg["leds_bottom"] + cfg["leds_left"]


def wiring_order(cfg):
    """For each LED along the strip, its index in the standard order (clockwise from top left)."""
    top, right, bottom = cfg["leds_top"], cfg["leds_right"], cfg["leds_bottom"]
    total = led_total(cfg)
    start = {"top_left": 0, "top_right": top, "bottom_right": top + right,
             "bottom_center": top + right + bottom // 2, "bottom_left": top + right + bottom}[cfg["start"]]
    steps = np.arange(total)
    return (start + steps) % total if cfg["direction"] == "cw" else (start - 1 - steps) % total


def _split(line, count):
    """Average an (n, 3) line of pixels into `count` equal segments."""
    if count <= 0:
        return np.zeros((0, 3), np.float32)
    n = line.shape[0]
    edges = np.arange(count + 1) * n / count
    starts = np.minimum(edges[:-1].astype(int), n - 1)
    ends = np.maximum(np.ceil(edges[1:]).astype(int), starts + 1)
    total = np.concatenate([np.zeros((1, 3)), np.cumsum(line, axis=0, dtype=np.float64)])
    return ((total[ends] - total[starts]) / (ends - starts)[:, None]).astype(np.float32)


def zone_colours(frame, cfg, bars=(0, 0, 0, 0)):
    """Colour for every LED in standard order, as float RGB 0..255."""
    top, right, bottom, left = bars
    h, w = frame.shape[:2]
    picture = frame[top:h - bottom, left:w - right]
    ph, pw = picture.shape[:2]
    depth = cfg["depth"] / 100
    dv, dh = max(1, round(ph * depth)), max(1, round(pw * depth))
    n_bottom = cfg["leds_bottom"]
    gap = cfg["bottom_gap"] if n_bottom else 0      # LEDs missing in the middle of the bottom edge (TV stand)
    lower = _split(picture[-dv:].mean(axis=0)[::-1], n_bottom + gap)
    if gap:
        cut = n_bottom // 2
        lower = np.concatenate([lower[:cut], lower[cut + gap:]])
    return np.concatenate([
        _split(picture[:dv].mean(axis=0), cfg["leds_top"]),
        _split(picture[:, -dh:].mean(axis=1), cfg["leds_right"]),
        lower,
        _split(picture[:, :dh].mean(axis=1)[::-1], cfg["leds_left"]),
    ])


class Smoother:
    """Exponential smoothing by elapsed time; a scene cut is followed quickly."""

    def __init__(self, tau):
        self.tau, self.value, self.last = tau, None, 0.0

    def __call__(self, target, now):
        if self.value is None or self.value.shape != target.shape or not self.tau:
            self.value = target.copy()
        else:
            alpha = 1 - np.exp(-min(now - self.last, 0.5) / self.tau)
            if np.abs(target - self.value).mean() > 60:
                alpha = max(alpha, 0.7)
            self.value += (target - self.value) * alpha
            near = np.abs(target - self.value) < 0.5
            self.value[near] = target[near]
        self.last = now
        return self.value


def correct(colours, cfg):
    """Saturation, gamma (LEDs are linear, screens are not) and brightness; returns uint8."""
    c = colours.astype(np.float32)
    grey = c @ np.array([0.299, 0.587, 0.114], np.float32)
    c = np.clip(grey[:, None] + (c - grey[:, None]) * cfg["saturation"] / 100, 0, 255)
    c = 255 * (c / 255) ** (cfg["gamma"] / 10) * cfg["brightness"] / 100
    return np.clip(c + 0.5, 0, 255).astype(np.uint8)


def layout_pattern(cfg):
    """Top red, right green, bottom blue, left yellow (the same as the board's layout test)."""
    colours = [(60, 0, 0), (0, 60, 0), (0, 0, 60), (60, 45, 0)]
    counts = [cfg["leds_top"], cfg["leds_right"], cfg["leds_bottom"], cfg["leds_left"]]
    return np.repeat(np.array(colours, np.uint8), counts, axis=0)


def finish(rgb, cfg):
    """Standard order -> the order of the strip and of its colour channels."""
    channels = ["rgb".index(c) for c in cfg["color_order"]]
    return rgb[wiring_order(cfg)][:, channels].tobytes()


# ---------- picture sources ----------

def reduce(pixels, width):
    step = max(1, width // SAMPLE_WIDTH)
    return pixels[step // 2::step, step // 2::step]


class _Segment(ctypes.Structure):
    _fields_ = [("shmseg", ctypes.c_ulong), ("shmid", ctypes.c_int),
                ("shmaddr", ctypes.c_void_p), ("readOnly", ctypes.c_int)]


class _Image(ctypes.Structure):       # the start of XImage; the rest is not needed
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int),
                ("format", ctypes.c_int), ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
                ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int),
                ("bitmap_pad", ctypes.c_int), ("depth", ctypes.c_int),
                ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int)]


class _PictureAttributes(ctypes.Structure):
    _fields_ = [("repeat", ctypes.c_int), ("alpha_map", ctypes.c_ulong), ("alpha_x", ctypes.c_int),
                ("alpha_y", ctypes.c_int), ("clip_x", ctypes.c_int), ("clip_y", ctypes.c_int),
                ("clip_mask", ctypes.c_ulong), ("graphics_exposures", ctypes.c_int),
                ("subwindow_mode", ctypes.c_int), ("poly_edge", ctypes.c_int), ("poly_mode", ctypes.c_int),
                ("dither", ctypes.c_ulong), ("component_alpha", ctypes.c_int)]


class _Scaler:
    """XRender: the graphics chip shrinks the screen into a small pixmap, so only that is copied."""

    def __init__(self, screen, width, height):
        x, d = screen.x, screen.display
        r = ctypes.CDLL(ctypes.util.find_library("Xrender") or "libXrender.so.1")
        vp, ul, ci, cu = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_uint
        for lib, name, res, args in (
                (r, "XRenderQueryExtension", ci, [vp, vp, vp]), (r, "XRenderFindVisualFormat", vp, [vp, vp]),
                (r, "XRenderCreatePicture", ul, [vp, ul, vp, ul, vp]), (r, "XRenderFreePicture", None, [vp, ul]),
                (r, "XRenderSetPictureTransform", None, [vp, ul, vp]),
                (r, "XRenderSetPictureFilter", None, [vp, ul, ctypes.c_char_p, vp, ci]),
                (r, "XRenderComposite", None, [vp, ci, ul, ul, ul, ci, ci, ci, ci, ci, ci, cu, cu]),
                (x, "XCreatePixmap", ul, [vp, ul, cu, cu, cu]), (x, "XFreePixmap", ci, [vp, ul])):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = res, args
        event, error = ci(), ci()
        if not r.XRenderQueryExtension(d, ctypes.byref(event), ctypes.byref(error)):
            raise OSError("no XRender")
        self.r, self.x, self.d = r, x, d
        self.size = (max(1, min(SAMPLE_WIDTH, width)), max(1, round(height * min(SAMPLE_WIDTH, width) / width)))
        pixel_format = r.XRenderFindVisualFormat(d, x.XDefaultVisual(d, screen.screen))
        attributes = _PictureAttributes(subwindow_mode=1)      # include the windows on the screen
        self.picture = r.XRenderCreatePicture(d, screen.root, pixel_format, 1 << 8, ctypes.byref(attributes))
        self.pixmap = x.XCreatePixmap(d, screen.root, *self.size, x.XDefaultDepth(d, screen.screen))
        self.small = r.XRenderCreatePicture(d, self.pixmap, pixel_format, 0, None)
        sx, sy = width / self.size[0], height / self.size[1]
        matrix = (ci * 9)(*(int(v * 65536) for v in (sx, 0, 0, 0, sy, 0, 0, 0, 1)))
        r.XRenderSetPictureTransform(d, self.picture, matrix)
        r.XRenderSetPictureFilter(d, self.picture, b"bilinear", None, 0)

    def draw(self):
        self.r.XRenderComposite(self.d, 1, self.picture, 0, self.small, 0, 0, 0, 0, 0, 0, *self.size)    # 1: copy

    def close(self):
        self.r.XRenderFreePicture(self.d, self.picture)
        self.r.XRenderFreePicture(self.d, self.small)
        self.x.XFreePixmap(self.d, self.pixmap)


class X11Screen:
    """The X display, shrunk by the graphics chip and read through shared memory."""

    def __init__(self):
        if os.environ.get("XDG_SESSION_TYPE") == "wayland" or (os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY")):
            raise Fatal("Screen capture needs the X11 desktop (sudo raspi-config > Advanced > Wayland > X11)")
        x = self.x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        ext = self.ext = ctypes.CDLL(ctypes.util.find_library("Xext") or "libXext.so.6")
        c = self.c = ctypes.CDLL(None, use_errno=True)
        vp, ul, ci, cu = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_uint
        for lib, name, res, args in (
                (x, "XOpenDisplay", vp, [ctypes.c_char_p]), (x, "XDefaultScreen", ci, [vp]),
                (x, "XRootWindow", ul, [vp, ci]), (x, "XDefaultVisual", vp, [vp, ci]),
                (x, "XDefaultDepth", ci, [vp, ci]), (x, "XSync", ci, [vp, ci]),
                (x, "XGetGeometry", ci, [vp, ul] + [vp] * 7), (x, "XFree", ci, [vp]),
                (x, "XCloseDisplay", ci, [vp]), (x, "XSetErrorHandler", vp, [vp]),
                (ext, "XShmQueryExtension", ci, [vp]),
                (ext, "XShmCreateImage", ctypes.POINTER(_Image), [vp, vp, cu, ci, vp, vp, cu, cu]),
                (ext, "XShmAttach", ci, [vp, vp]), (ext, "XShmDetach", ci, [vp, vp]),
                (ext, "XShmGetImage", ci, [vp, ul, vp, ci, ci, ul]),
                (c, "shmget", ci, [ci, ctypes.c_size_t, ci]), (c, "shmat", vp, [ci, vp, ci]),
                (c, "shmdt", ci, [vp]), (c, "shmctl", ci, [ci, ci, vp])):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = res, args
        self.display = x.XOpenDisplay(os.environ.get("DISPLAY", ":0").encode())
        if not self.display:
            raise OSError("cannot open the display")
        # The default handler ends the process; a failed grab is simply retried.
        self._handler = ctypes.CFUNCTYPE(ci, vp, vp)(lambda *_: 0)
        x.XSetErrorHandler(ctypes.cast(self._handler, vp))
        if not ext.XShmQueryExtension(self.display):
            raise Fatal("This X server has no shared memory extension")
        self.screen = x.XDefaultScreen(self.display)
        self.root = x.XRootWindow(self.display, self.screen)
        self.image = self.scaler = None
        self.size = None
        self.checked = 0.0

    def _geometry(self):
        root, a, b = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_int()
        w, h, border, depth = (ctypes.c_uint() for _ in range(4))
        if not self.x.XGetGeometry(self.display, self.root, *map(ctypes.byref, (root, a, b, w, h, border, depth))):
            raise OSError("cannot read the screen size")
        return w.value, h.value

    def _allocate(self, width, height):
        self._release()
        self.info = _Segment()
        image = self.ext.XShmCreateImage(self.display, self.x.XDefaultVisual(self.display, self.screen),
                                         self.x.XDefaultDepth(self.display, self.screen), 2, None,
                                         ctypes.byref(self.info), width, height)
        if not image or image.contents.bits_per_pixel != 32:
            raise Fatal("Screen capture needs a 24 or 32 bit display")
        bytes_needed = image.contents.bytes_per_line * height
        self.info.shmid = self.c.shmget(0, bytes_needed, 0o1600)
        if self.info.shmid < 0:
            raise OSError("cannot allocate shared memory")
        address = self.c.shmat(self.info.shmid, None, 0)
        self.info.shmaddr = image.contents.data = address
        self.ext.XShmAttach(self.display, ctypes.byref(self.info))
        self.x.XSync(self.display, 0)
        self.c.shmctl(self.info.shmid, 0, None)    # IPC_RMID: freed once both sides let go
        stride = image.contents.bytes_per_line // 4
        buffer = (ctypes.c_uint8 * bytes_needed).from_address(address)
        self.pixels = np.frombuffer(buffer, np.uint8).reshape(height, stride, 4)[:, :width]
        self.image = image

    def _release(self):
        if self.image:
            self.ext.XShmDetach(self.display, ctypes.byref(self.info))
            self.x.XSync(self.display, 0)
            self.pixels = None
            self.c.shmdt(self.info.shmaddr)
            self.x.XFree(self.image)
            self.image = None

    def read(self):
        now = time.monotonic()
        if now - self.checked > 2:          # the resolution can change under us
            self.checked = now
            size = self._geometry()
            if size != self.size:
                self._resize(*size)
        source = self.root
        if self.scaler:
            self.scaler.draw()
            source = self.scaler.pixmap
        if not self.ext.XShmGetImage(self.display, source, self.image, 0, 0, ctypes.c_ulong(-1).value):
            self.size, self.checked = None, 0.0
            return None
        pixels = self.pixels if self.scaler else reduce(self.pixels, self.size[0])
        return pixels[:, :, 2::-1].copy()     # BGRX -> RGB

    def _resize(self, width, height):
        if self.scaler:
            self.scaler.close()
            self.scaler = None
        try:
            self.scaler = _Scaler(self, width, height)
        except (OSError, AttributeError):       # no XRender: copy the whole screen (more work for the Pi)
            pass
        self._allocate(*(self.scaler.size if self.scaler else (width, height)))
        self.size = (width, height)

    def close(self):
        if self.scaler:
            self.scaler.close()
        self._release()
        self.x.XCloseDisplay(self.display)


class CaptureCard:
    """An HDMI capture card (V4L2), for a set-top box or console. ffmpeg does the scaling."""
    W, H = SAMPLE_WIDTH, 135

    def __init__(self, device, fps, input_args=None):
        self.args = ["ffmpeg", "-nostdin", "-loglevel", "error",
                     *(input_args or ["-f", "v4l2", "-thread_queue_size", "4", "-i", device]),
                     "-vf", f"fps={fps},scale={self.W}:{self.H}:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
        self.device, self.process = device, None
        self.latest, self.started, self.seen = None, 0.0, 0.0

    def _start(self):
        self.latest = None
        self.started = self.seen = time.monotonic()
        try:
            self.process = subprocess.Popen(self.args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            raise Fatal("ffmpeg is not installed") from None
        threading.Thread(target=self._pump, args=(self.process,), daemon=True).start()

    def _pump(self, process):
        size = self.W * self.H * 3
        while True:
            data = process.stdout.read(size)
            if len(data) < size:
                return
            self.latest = np.frombuffer(data, np.uint8).reshape(self.H, self.W, 3)
            self.seen = time.monotonic()

    def read(self):
        now = time.monotonic()
        if self.process is None:
            self._start()
        elif now - self.seen > 5:
            if now - self.started > 8:          # try again, but not in a tight loop
                self.close()
                self._start()
            raise OSError(f"No picture from {self.device}")
        return self.latest

    def close(self):
        if self.process:
            self.process.kill()
            self.process.wait()
            self.process = None


class Bridge:
    """Ready-made LED colours from local software (Hyperion/HyperHDR "udpraw"), as raw RGB datagrams."""

    def __init__(self, port):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind(("127.0.0.1", port))
        except OSError as e:
            raise Fatal(f"UDP port {port} is in use: {e.strerror}") from None

    def read(self, timeout=0.5):
        """The newest datagram, or None."""
        data = None
        self.sock.settimeout(timeout)
        try:
            data = self.sock.recv(65535)
            self.sock.setblocking(False)
            while True:                     # drop anything that queued up
                data = self.sock.recv(65535)
        except (BlockingIOError, socket.timeout):
            return data

    def close(self):
        self.sock.close()


# ---------- outputs (all colour data travels over UDP) ----------

class Output:
    PORT = 0
    MAX_FPS = 30
    note = "Sending"
    ok = True
    fatal = None

    def __init__(self, cfg):
        self.host, self.port = cfg["host"], cfg["port"] or self.PORT
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.address, self.resolved = None, 0.0

    def _send(self, packet):
        now = time.monotonic()
        if self.address is None or now - self.resolved > 300:    # .local names are slow to look up
            if now - self.resolved < 5:
                return
            self.resolved = now
            try:
                self.address = (socket.gethostbyname(self.host), self.port)
                self.note, self.ok = "Sending", True
            except OSError:
                self.note, self.ok = f"Cannot find {self.host}", False
                return
        try:
            self.sock.sendto(packet, self.address)
        except OSError as e:
            self.note, self.ok = f"Cannot send: {e.strerror}", False

    def send(self, rgb):
        self._send(rgb)

    def close(self):
        self.sock.close()


class RawUDP(Output):
    """Plain RGB bytes (Hyperion "udpraw" receivers, own sketches)."""
    PORT = 19446


class Wled(Output):
    """WLED realtime UDP: DRGB, or DNRGB for strips over 490 LEDs. WLED returns to its effect after 2 s."""
    PORT = 21324
    TIMEOUT = 2

    def send(self, rgb):
        if len(rgb) <= 490 * 3:
            return self._send(bytes((2, self.TIMEOUT)) + rgb)
        for start in range(0, len(rgb) // 3, 489):
            self._send(bytes((4, self.TIMEOUT, start >> 8, start & 255)) + rgb[start * 3:(start + 489) * 3])


class Ddp(Output):
    """Distributed Display Protocol (WLED, ESPixelStick, Pixelblaze, Falcon)."""
    PORT = 4048
    sequence = 0

    def send(self, rgb):
        self.sequence = self.sequence % 15 + 1
        for offset in range(0, len(rgb), 1440):
            chunk = rgb[offset:offset + 1440]
            flags = 0x41 if offset + 1440 >= len(rgb) else 0x40     # version 1; push on the last packet
            self._send(bytes((flags, self.sequence, 0x0B, 1)) + offset.to_bytes(4, "big")
                       + len(chunk).to_bytes(2, "big") + chunk)


class E131(Output):
    """E1.31 / sACN unicast, 170 LEDs per universe starting at universe 1."""
    PORT = 5568
    sequence = 0

    def __init__(self, cfg):
        super().__init__(cfg)
        self.cid = uuid.uuid4().bytes

    def packet(self, universe, data):
        n = len(data) + 1           # DMX start code plus the channels

        def flags(length):
            return (0x7000 | length).to_bytes(2, "big")
        root = b"\x00\x10\x00\x00ASC-E1.17\x00\x00\x00" + flags(109 + n) + (4).to_bytes(4, "big") + self.cid
        framing = (flags(87 + n) + (2).to_bytes(4, "big") + b"PULSE TV Launcher".ljust(64, b"\0")
                   + bytes((100, 0, 0, self.sequence, 0)) + universe.to_bytes(2, "big"))
        dmp = flags(10 + n) + b"\x02\xa1\x00\x00\x00\x01" + n.to_bytes(2, "big") + b"\x00" + data
        return root + framing + dmp

    def send(self, rgb):
        self.sequence = (self.sequence + 1) % 256
        for i in range(0, len(rgb), 510):
            self._send(self.packet(i // 510 + 1, rgb[i:i + 510]))


class PulseEsp(Output):
    """The PULSE ESP32 board: a session over HTTP, frames over UDP."""
    PORT = 4048
    MAX_FPS = 25
    HTTP = 5000

    def __init__(self, cfg):
        super().__init__(cfg)
        self.token, self.tv_id = cfg.get("token", ""), cfg.get("tv_id") or str(uuid.uuid4())
        if not self.token:
            raise Fatal("Enter the TV token first")
        self.leds, self.udp_port = led_total(cfg), self.port
        self.session = None
        self.note, self.ok = "Connecting", False
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.maintain, daemon=True)
        self.thread.start()

    def _post(self, path, headers):
        address = socket.gethostbyname(self.host)
        conn = http.client.HTTPConnection(address, self.HTTP, timeout=8)
        try:
            conn.request("POST", path, headers=headers)
            reply = conn.getresponse()
            body = reply.read()
            try:
                body = json.loads(body)
            except ValueError:
                body = {}
            self.host_ip = address
            return reply.status, body if isinstance(body, dict) else {}
        finally:
            conn.close()

    def _mode(self, mode):
        if mode == "tv_sync":
            count = f" ({self.leds} LEDs)" if self.leds else ""
            self.note, self.ok = f"Connected{count}", True
        else:
            self.note, self.ok = "Connected, but the board's dashboard is not set to TV sync", False

    def step(self):
        """Connect or ping once; returns the seconds to wait before the next step."""
        if self.session is None:
            status, body = self._post("/tv/connect", {"X-TV-Id": self.tv_id, "X-TV-Token": self.token})
            if status == 200:
                self.leds = int(body.get("leds") or self.leds)
                # Frames must go to, and come from, the addresses used to connect.
                self.address = (self.host_ip, int(body.get("udp_port") or self.udp_port))
                self.session = bytes.fromhex(body["session"])
                self._mode(body.get("mode"))
                return 4
            if status == 409:
                self.note, self.ok = "Another TV is connected to the board; waiting", False
                return min(60, max(1, body.get("retry_after_s", 15)))
            if status in (400, 401):
                self.fatal = "The board refused the TV token" if status == 401 else "The board refused this TV's id"
                return 0
            self.note, self.ok = f"The board answered {status}", False
            return 4
        status, body = self._post("/tv/ping", {"X-TV-Session": self.session.hex()})
        if status == 410:
            self.session = None
            self.note, self.ok = "Session ended; reconnecting", False
            return 0
        if status == 200:
            self._mode(body.get("mode"))
        return 4

    def maintain(self):
        while not self.stopping.is_set() and not self.fatal:
            wait = 4
            try:
                wait = self.step()
            except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                self.note, self.ok = f"Cannot reach the board at {self.host}", False
            self.stopping.wait(wait)

    def send(self, rgb):
        session, address = self.session, self.address
        if not session or not address:
            return
        rgb = rgb[:self.leds * 3].ljust(self.leds * 3, b"\0")
        try:
            self.sock.sendto(b"TV" + session + rgb, address)
        except OSError:
            pass

    def close(self):
        self.stopping.set()
        self.thread.join(2)
        if self.session:
            try:
                self._post("/tv/disconnect", {"X-TV-Session": self.session.hex()})
            except (OSError, ValueError, http.client.HTTPException):
                pass
            self.session = None
        super().close()


OUTPUTS = {"pulse_esp": PulseEsp, "wled": Wled, "ddp": Ddp, "e131": E131, "udpraw": RawUDP}


# ---------- the loop ----------

def make_source(cfg):
    if cfg["source"] == "capture":
        return CaptureCard(cfg["video_device"], cfg["fps"])
    if cfg["source"] == "bridge":
        return Bridge(cfg["listen_port"])
    return X11Screen()


def run(cfg, commands, report, stop, output=None, source=None):
    """Stream until `stop` is set. Raises Fatal for problems that need the user."""
    output = output or OUTPUTS[cfg["output"]](cfg)
    try:
        bridge = cfg["source"] == "bridge"
        bars, smooth = Bars(cfg["black_bars"]), Smoother(TAU[cfg["smooth"]])
        interval = 1 / min(cfg["fps"], output.MAX_FPS)
        last = None
        sent = changed = reported = test_until = 0.0
        frames = 0
        problem = ""
        deadline = time.monotonic()
        while not stop.is_set():
            now = time.monotonic()
            while not commands.empty():
                command = commands.get()
                if isinstance(command, dict) and "test" in command:
                    test_until = now + max(1, min(60, float(command["test"])))
            if output.fatal:
                raise Fatal(output.fatal)
            data = None
            try:
                if now < test_until:
                    data = finish(layout_pattern(cfg), cfg)
                    smooth.value = None
                elif bridge:
                    source = source or make_source(cfg)
                    data = source.read(0.2)
                else:
                    source = source or make_source(cfg)     # opened late: the layout test needs no picture
                    frame = source.read()
                    if frame is not None:
                        colours = zone_colours(frame, cfg, bars.update(frame, now))
                        data = finish(correct(smooth(colours, now), cfg), cfg)
                problem = ""
            except OSError as e:
                problem = str(e)
                stop.wait(1)
            if data is not None:
                if data != last:
                    changed = now
                # A still picture only needs repeating often enough that the lights do not time out.
                if data != last or now - sent >= (interval if now - changed < 1 else 0.5) - 0.001:
                    output.send(data)
                    last, sent, frames = data, now, frames + 1
            if now - reported >= 1:
                report({"state": "running" if output.ok and not problem else "waiting",
                        "message": problem or output.note,
                        "fps": round(frames / (now - reported)) if reported else 0, "bars": list(bars.held)})
                reported, frames = now, 0
            # Read a still screen less often: on a launcher that is most of the day.
            deadline = max(deadline + (interval if now - changed < 2 else max(interval, 0.125)), time.monotonic())
            if not bridge:
                stop.wait(deadline - time.monotonic())
            elif data is not None:
                stop.wait(max(0, sent + interval - time.monotonic()))
    finally:
        output.close()
        if source:
            source.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--test", action="store_true", help="light the layout test instead of the screen")
    parser.add_argument("--host", default=os.environ.get("ESP_TV_HOST", "esp32-tv.local"))
    parser.add_argument("--id-file", type=Path, default=Path.home() / ".config/esp-tv/id")
    parser.add_argument("--seconds", type=float, help="stop after this long")
    args = parser.parse_args()
    by_hand = args.test or args.seconds
    stop, commands = threading.Event(), queue.Queue()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    if by_hand:
        args.id_file.parent.mkdir(parents=True, exist_ok=True)
        if not args.id_file.exists():
            args.id_file.write_text(str(uuid.uuid4()))
        cfg = {**DEFAULTS, "output": "pulse_esp", "host": args.host, "token": os.environ.get("ESP_TV_TOKEN", ""),
               "tv_id": args.id_file.read_text().strip()}
        if args.test:
            commands.put({"test": args.seconds or 60})
        if args.seconds:
            threading.Timer(args.seconds, stop.set).start()
    else:
        cfg = {**DEFAULTS, **json.loads(sys.stdin.readline())}

        def listen():
            for line in sys.stdin:
                try:
                    commands.put(json.loads(line))
                except ValueError:
                    pass
            stop.set()
        threading.Thread(target=listen, daemon=True).start()

    printed = [None]

    def report(status):
        if by_hand:
            if status["message"] != printed[0]:
                printed[0] = status["message"]
                print(status["message"], flush=True)
        else:
            try:
                print(json.dumps(status), flush=True)
            except OSError:
                stop.set()

    try:
        os.nice(5)      # video playback comes first
        run(cfg, commands, report, stop)
    except Fatal as e:
        report({"state": "error", "message": str(e), "fps": 0, "bars": [0, 0, 0, 0]})
        return EXIT_FATAL
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
