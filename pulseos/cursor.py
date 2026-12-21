# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Hide the mouse pointer on the TV while PULSE is on.

The X server hides it only for as long as our connection is open, so it comes back by itself
when PULSE exits, even after a crash. The air mouse draws its own pointer inside the page.
Settings > Remote > "Show mouse pointer" leaves it visible, for a real mouse or trackpad.
"""
import ctypes
import ctypes.util
import logging
import os
import threading

log = logging.getLogger("pulse")

_held = None
_lock = threading.Lock()   # the setting is changed from web server threads


def apply(visible):
    """Follow the "Show mouse pointer" setting, at start and whenever it changes."""
    with _lock:
        if visible:
            show()
        else:
            hide()


def hide():
    """True when the pointer is now hidden."""
    global _held
    if _held:
        return True
    try:
        x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        fixes = ctypes.CDLL(ctypes.util.find_library("Xfixes") or "libXfixes.so.3")
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = x.XFlush.argtypes = x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        fixes.XFixesQueryExtension.argtypes = [ctypes.c_void_p] * 3
        fixes.XFixesHideCursor.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        display = x.XOpenDisplay(os.environ.get("DISPLAY", ":0").encode())
        if not display:
            return False
        event, error = ctypes.c_int(), ctypes.c_int()
        if not fixes.XFixesQueryExtension(display, ctypes.byref(event), ctypes.byref(error)):
            x.XCloseDisplay(display)
            return False
        fixes.XFixesHideCursor(display, x.XDefaultRootWindow(display))
        x.XFlush(display)
    except (OSError, AttributeError) as e:
        log.warning("cannot hide the pointer: %s", e)
        return False
    _held = (x, display)
    return True


def show():
    global _held
    if _held:
        x, display = _held
        x.XCloseDisplay(display)
        _held = None
