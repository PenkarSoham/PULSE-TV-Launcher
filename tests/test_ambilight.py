# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
import json
import os
import queue
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("PULSE_DATA", tempfile.mkdtemp())
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from pulseos import ambilight, ambilight_worker as w  # noqa: E402

RED, GREEN, BLUE, YELLOW = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)


def picture(bars=(0, 0, 0, 0), h=135, wd=240):
    """Black frame with coloured edges inside the given bars (top, right, bottom, left)."""
    top, right, bottom, left = bars
    f = np.zeros((h, wd, 3), np.uint8)
    inner = f[top:h - bottom, left:wd - right]
    inner[:] = (90, 90, 90)
    inner[:, :30] = YELLOW
    inner[:, -30:] = GREEN
    inner[:20] = RED
    inner[-20:] = BLUE
    return f


def config(**extra):
    return {**w.DEFAULTS, **extra}


def settle(bars, frame, seconds=1.0, start=0.0):
    out = None
    for i in range(int(seconds * 10) + 1):
        out = bars.update(frame, start + i / 10)
    return out


class BarsTest(unittest.TestCase):
    def test_letterbox_top_and_bottom(self):
        self.assertEqual(settle(w.Bars(), picture((17, 0, 17, 0))), (17, 0, 17, 0))

    def test_pillarbox(self):
        self.assertEqual(settle(w.Bars(), picture((0, 30, 0, 30))), (0, 30, 0, 30))

    def test_lights_use_the_picture_not_the_bar(self):
        frame = picture((17, 0, 17, 0))
        bars = settle(w.Bars(), frame)
        leds = w.zone_colours(frame, config(), bars)
        self.assertEqual(tuple(leds[24]), RED)          # middle of the top
        self.assertEqual(tuple(leds[74 + 24]), BLUE)    # middle of the bottom
        self.assertEqual(tuple(w.zone_colours(frame, config())[24]), (0, 0, 0))

    def test_subtitles_do_not_end_the_bar(self):
        frame = picture((17, 0, 17, 0))
        frame[125:131, 60:180:7] = 255                   # thin bright strokes inside the lower bar
        self.assertEqual(settle(w.Bars(), frame)[2], 17)

    def test_one_dark_moment_does_not_move_the_zone(self):
        bars = w.Bars()
        dim_top = picture()
        dim_top[:20] = 0
        settle(bars, picture(), 1)
        self.assertEqual(bars.update(dim_top, 2.0)[0], 0)
        self.assertEqual(bars.update(dim_top, 2.3)[0], 0)
        self.assertEqual(bars.update(dim_top, 2.7)[0], 20)

    def test_content_in_the_bar_is_followed_at_once(self):
        bars = w.Bars()
        settle(bars, picture((17, 0, 17, 0)))
        self.assertEqual(bars.update(picture(), 5.0), (0, 0, 0, 0))

    def test_dark_scene_keeps_the_bars_it_had(self):
        bars = w.Bars()
        settle(bars, picture((17, 0, 17, 0)))
        self.assertEqual(settle(bars, np.zeros((135, 240, 3), np.uint8), 2, start=5), (17, 0, 17, 0))

    def test_never_looks_past_a_quarter(self):
        frame = picture((40, 0, 0, 0))                   # 30 % black at the top
        self.assertEqual(settle(w.Bars(), frame)[0], 0)

    def test_limited_range_black_is_black(self):
        frame = picture((17, 0, 17, 0))
        frame[frame.sum(axis=2) == 0] = 16
        self.assertEqual(settle(w.Bars(), frame), (17, 0, 17, 0))

    def test_can_be_turned_off(self):
        self.assertEqual(settle(w.Bars(False), picture((17, 0, 17, 0))), (0, 0, 0, 0))


class LayoutTest(unittest.TestCase):
    def test_default_is_clockwise_from_top_left(self):
        leds = w.zone_colours(picture(), config())
        self.assertEqual(len(leds), 148)
        for index, colour in ((24, RED), (61, GREEN), (98, BLUE), (135, YELLOW)):
            self.assertEqual(tuple(leds[index]), colour, index)
        self.assertEqual(w.wiring_order(config()).tolist(), list(range(148)))

    def test_every_start_and_direction_is_a_reordering(self):
        for start in ambilight.CHOICES["start"]:
            for direction in ("cw", "ccw"):
                order = w.wiring_order(config(start=start, direction=direction))
                self.assertEqual(sorted(order.tolist()), list(range(148)), (start, direction))
        self.assertEqual(w.wiring_order(config(start="bottom_left", direction="ccw"))[0], 122)   # left end of the bottom
        self.assertEqual(w.wiring_order(config(start="bottom_center"))[0], 98)

    def test_three_sides_and_a_gap(self):
        cfg = config(leds_top=30, leds_right=17, leds_bottom=0, leds_left=17)
        self.assertEqual(len(w.zone_colours(picture(), cfg)), 64)
        self.assertEqual(len(w.zone_colours(picture(), config(bottom_gap=9))), 148)

    def test_more_leds_than_pixels(self):
        self.assertEqual(len(w.zone_colours(picture(h=20, wd=40), config(leds_top=300))), 399)

    def test_colour_order(self):
        rgb = np.array([[1, 2, 3]] * 148, np.uint8)
        self.assertEqual(w.finish(rgb, config(color_order="grb"))[:3], bytes((2, 1, 3)))

    def test_correction(self):
        cfg = config(gamma=10, saturation=100, brightness=50)
        self.assertEqual(w.correct(np.array([[200, 100, 0]], np.float32), cfg).tolist(), [[100, 50, 0]])
        self.assertLess(w.correct(np.array([[128, 128, 128]], np.float32), config())[0][0], 70)

    def test_smoothing_eases_but_follows_a_cut(self):
        s = w.Smoother(0.1)
        s(np.zeros((2, 3), np.float32), 0.0)
        self.assertLess(s(np.full((2, 3), 40, np.float32), 0.04)[0][0], 20)
        self.assertGreater(s(np.full((2, 3), 250, np.float32), 0.08)[0][0], 150)


class SettingsTest(unittest.TestCase):
    def test_bad_values_are_ignored_and_numbers_limited(self):
        now = dict(ambilight.core.DEFAULT_SETTINGS["ambilight"])
        out = ambilight.clean(now, {"fps": 500, "host": "a b; rm", "output": "nope", "video_device": "/etc/passwd",
                                    "brightness": "80", "leds_top": 30, "unknown": 1, "enabled": 1})
        self.assertEqual(out["fps"], 30)
        self.assertEqual({**out, "fps": 25, "leds_top": 49}, now)

    def test_no_leds_at_all_is_refused(self):
        now = dict(ambilight.core.DEFAULT_SETTINGS["ambilight"])
        self.assertEqual(ambilight.clean(now, {"leds_top": 0, "leds_right": 0, "leds_bottom": 0, "leds_left": 0}), now)

    def test_defaults_agree(self):
        stored = dict(ambilight.core.DEFAULT_SETTINGS["ambilight"])
        self.assertEqual(stored.pop("enabled"), False)
        self.assertEqual(stored, w.DEFAULTS)


class OutputTest(unittest.TestCase):
    def setUp(self):
        self.rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.rx.bind(("127.0.0.1", 0))
        self.rx.settimeout(2)
        self.addCleanup(self.rx.close)

    def send(self, kind, leds):
        out = w.OUTPUTS[kind](config(host="127.0.0.1", port=self.rx.getsockname()[1]))
        self.addCleanup(out.close)
        out.send((bytes(range(256)) * 8)[:leds * 3])

    def test_wled(self):
        self.send("wled", 148)
        data = self.rx.recv(2048)
        self.assertEqual((data[:2], len(data)), (b"\x02\x02", 446))

    def test_wled_long_strip(self):
        self.send("wled", 600)
        first, second = self.rx.recv(4096), self.rx.recv(4096)
        self.assertEqual((first[:4], len(first)), (b"\x04\x02\x00\x00", 4 + 489 * 3))
        self.assertEqual((second[:4], len(second)), (b"\x04\x02\x01\xe9", 4 + 111 * 3))

    def test_ddp(self):
        self.send("ddp", 600)
        first, second = self.rx.recv(4096), self.rx.recv(4096)
        self.assertEqual((first[0], second[0]), (0x40, 0x41))
        self.assertEqual(int.from_bytes(second[4:8], "big"), 1440)
        self.assertEqual(int.from_bytes(second[8:10], "big"), 360)

    def test_e131(self):
        self.send("e131", 148)
        data = self.rx.recv(2048)
        self.assertEqual(len(data), 126 + 444)
        self.assertEqual(data[4:16], b"ASC-E1.17\0\0\0")
        self.assertEqual(int.from_bytes(data[16:18], "big") & 0x0FFF, len(data) - 16)
        self.assertEqual(int.from_bytes(data[113:115], "big"), 1)
        self.assertEqual(int.from_bytes(data[123:125], "big"), 445)

    def test_raw(self):
        self.send("udpraw", 10)
        self.assertEqual(self.rx.recv(2048), bytes(range(30)))


class FakeBoard:
    """The ESP32 protocol of the TV sync guide, on this computer."""
    TOKEN = "right-token"
    SESSION = "00112233445566aa"

    def __init__(self):
        board = self
        self.calls, self.busy, self.gone, self.mode = [], False, False, "tv_sync"
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("127.0.0.1", 0))
        self.udp.settimeout(3)

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                board.calls.append((self.path, dict(self.headers)))
                status, body = 200, {"mode": board.mode}
                if self.path == "/tv/connect":
                    if self.headers["X-TV-Token"] != board.TOKEN:
                        status, body = 401, {"error": "token"}
                    elif board.busy:
                        status, body = 409, {"retry_after_s": 1}
                    else:
                        body.update(session=board.SESSION, udp_port=board.udp.getsockname()[1], leds=148)
                elif self.path == "/tv/ping" and board.gone:
                    status, board.gone = 410, False
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def output(self, token=TOKEN):
        out = w.PulseEsp.__new__(w.PulseEsp)
        out.HTTP = self.http.server_address[1]
        out.__init__(config(host="127.0.0.1", token=token, tv_id="test-tv-0001"))
        return out

    def close(self):
        self.http.shutdown()
        self.http.server_close()
        self.udp.close()


def wait_for(check, seconds=3):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not check():
        time.sleep(0.02)
    return check()


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.board = FakeBoard()
        self.addCleanup(self.board.close)

    def test_session_frames_and_disconnect(self):
        out = self.board.output()
        self.assertTrue(wait_for(lambda: out.session))
        out.send(bytes([7]) * 444)
        data = self.board.udp.recv(2048)
        self.assertEqual(len(data), 454)
        self.assertEqual(data[:10], b"TV" + bytes.fromhex(FakeBoard.SESSION))
        self.assertEqual(data[10:], bytes([7]) * 444)
        out.close()
        self.assertEqual(self.board.calls[-1][0], "/tv/disconnect")

    def test_wrong_token_is_fatal_and_not_retried(self):
        out = self.board.output("wrong")
        self.addCleanup(out.close)
        self.assertTrue(wait_for(lambda: out.fatal))
        time.sleep(0.3)
        self.assertEqual(len(self.board.calls), 1)

    def test_busy_board_is_retried(self):
        self.board.busy = True
        out = self.board.output()
        self.addCleanup(out.close)
        self.assertTrue(wait_for(lambda: "Another TV" in out.note))
        self.board.busy = False
        self.assertTrue(wait_for(lambda: out.session))

    def test_ended_session_reconnects(self):
        out = self.board.output()
        self.addCleanup(out.close)
        self.assertTrue(wait_for(lambda: out.session))
        self.board.gone = True
        self.assertEqual(out.step(), 0)
        self.assertEqual(out.step(), 4)
        self.assertTrue(out.session)

    def test_other_dashboard_mode_is_reported(self):
        self.board.mode = "rainbow"
        out = self.board.output()
        self.addCleanup(out.close)
        self.assertTrue(wait_for(lambda: out.session))
        self.assertIn("not set to TV sync", out.note)

    def test_the_whole_loop(self):
        class Source:
            def read(self):
                return picture((17, 0, 17, 0))

            def close(self):
                pass
        out, stop, seen = self.board.output(), threading.Event(), []
        self.assertTrue(wait_for(lambda: out.session))
        cfg = config(gamma=10, saturation=100)
        t = threading.Thread(target=w.run, args=(cfg, queue.Queue(), seen.append, stop, out, Source()))
        t.start()
        start, frames = time.monotonic(), []
        while time.monotonic() - start < 2:
            frames.append(self.board.udp.recv(2048))
        stop.set()
        t.join(5)
        last = frames[-1][10:]
        self.assertEqual(last[24 * 3:25 * 3], bytes(RED))
        self.assertEqual(last[98 * 3:99 * 3], bytes(BLUE))
        self.assertLessEqual(len(frames), 2 * 25 + 2)
        self.assertEqual(self.board.calls[-1][0], "/tv/disconnect")


class BridgeTest(unittest.TestCase):
    def test_newest_datagram_wins(self):
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        bridge = w.Bridge(port)
        self.addCleanup(bridge.close)
        self.assertIsNone(bridge.read(0.05))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as tx:
            for data in (b"old", b"new"):
                tx.sendto(data, ("127.0.0.1", port))
        time.sleep(0.1)
        self.assertEqual(bridge.read(), b"new")


if __name__ == "__main__":
    unittest.main()
