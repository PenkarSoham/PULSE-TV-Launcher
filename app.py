#!/usr/bin/env python3
# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Start PULSE: web server, browser, TV remote bridge and background services.

    python app.py               normal start
    python app.py --no-browser  server only (development)
"""
import argparse
import fcntl
import logging
import os
import signal
import subprocess
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

BASE = Path(__file__).resolve().parent
RESTART = 75  # exit status that tells run.sh to start PULSE again


def main():
    parser = argparse.ArgumentParser(description="PULSE TV Launcher")
    parser.add_argument("--no-browser", action="store_true", help="run the server without Chromium")
    parser.add_argument("--no-cec", action="store_true", help="do not use HDMI-CEC")
    args = parser.parse_args()

    try:
        from dotenv import load_dotenv
        load_dotenv(BASE / ".env")
    except ImportError:
        pass

    from pulseos import core

    lock = open(core.DATA / "pulse.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("PULSE is already running.", file=sys.stderr)
        return 0

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(threadName)s: %(message)s",
                        handlers=[logging.StreamHandler(),
                                  RotatingFileHandler(core.DATA / "pulse.log", maxBytes=1_000_000, backupCount=3)])

    splash = None
    if not args.no_browser:
        splash = subprocess.Popen([sys.executable, str(BASE / "pulseos" / "splash.py")], env=core.gui_env(),
                                  stderr=subprocess.DEVNULL)

    def close_splash():
        if splash and splash.poll() is None:
            splash.terminate()

    from waitress import create_server

    from pulseos import addons, cursor, services, system, wallpapers
    from pulseos.agent import wake
    from pulseos.ambilight import controller as backlight
    from pulseos.api import app, hooks
    from pulseos.browser import browser
    from pulseos.cec import bridge
    from pulseos.integrity import check, guard, restore_empty_files

    core.migrate_legacy()
    addons.load_all(app)   # blueprints must be mounted before the first request

    stop = threading.Event()
    outcome = {"code": 0}

    def finish(code=0):
        outcome["code"] = code
        stop.set()
        browser.shutdown()

    def request_restart():
        core.spawn(finish, RESTART, name="restart")

    def apply_pointer():
        if not args.no_browser:   # without PULSE on the TV, the pointer is left alone
            cursor.apply(core.settings.get()["show_pointer"])

    hooks.update(ui_ready=close_splash, restart=request_restart, pointer=apply_pointer)
    server = create_server(app, host=os.environ.get("PULSE_HOST", "0.0.0.0"), port=core.PORT, threads=12,
                           max_request_body_size=1024 * 1024 * 1024, ident="PULSE")
    core.spawn(server.run, name="http")

    # After an unclean shutdown the TV offers a check ("Check now" or "Skip for now") once the boot animation is over.
    if guard.start():
        restored = restore_empty_files()
        if restored:
            logging.getLogger("pulse").warning("restored empty files: %s", ", ".join(restored))
        if core.settings.get()["integrity_check"]:
            logging.getLogger("pulse").warning("previous shutdown was not clean; offering an integrity check")
            check.state["unclean"] = True
        else:
            # Settings > System > "Check after a failed shutdown" is off: note it and ask nothing.
            logging.getLogger("pulse").warning("previous shutdown was not clean; integrity check is turned off in settings")
            guard.resolve()

    # Shut down from a thread: the main thread may be blocked waiting for Chromium.
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: core.spawn(finish, 0, name="stop"))

    wallpapers.clear_casts()   # casts are shown once and never kept across restarts
    core.spawn(system.configure_display, name="display")
    core.spawn(services.monitor, stop, name="monitor")
    core.spawn(services.update_checker, stop, name="updates")
    core.spawn(wake.run, name="wake-word")
    core.spawn(backlight.apply, name="ambilight-apply")
    if not args.no_cec:
        core.spawn(bridge.run, name="cec")

    try:
        if args.no_browser:
            while not stop.wait(1):
                pass
        else:
            timer = threading.Timer(60, close_splash)
            timer.daemon = True
            timer.start()
            apply_pointer()
            core.spawn(browser.watch_connection, name="browser-watch")
            browser.supervise(lambda: stop.set())
    finally:
        stop.set()
        close_splash()
        backlight.shutdown()
        bridge.shutdown()
        cursor.show()
        system.close_native()
    return outcome["code"]


if __name__ == "__main__":
    code = main()
    # Daemon threads (server, readers) must not delay exit.
    logging.shutdown()
    os._exit(code)
