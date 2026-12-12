# TV backlight sync

PULSE can drive an LED strip behind the TV so that it follows the picture.
Turn it on in **Settings > TV backlight**. Colour data travels over UDP.

## Controllers

| Type | What it is | Usual UDP port |
|---|---|---|
| WLED (default) | WLED realtime UDP (DRGB / DNRGB). Set the strip length in WLED to the same total | 21324 |
| PULSE ESP32 board | Session over HTTP (port 5000), frames over UDP; needs the board's `TV_TOKEN` | 4048 |
| DDP | ESPixelStick, Pixelblaze, Falcon, WLED | 4048 |
| E1.31 / sACN | Unicast, 170 LEDs per universe from universe 1 | 5568 |
| Raw RGB | Three bytes per LED in one datagram (own sketches, Hyperion `udpraw` receivers) | 19446 |

USB serial strips (Adalight) are not supported.

## Picture source

* **This TV box**: everything on its screen. Needs the X11 desktop, not Wayland.
  Protected video that shows as black in a screenshot is black here too.
* **HDMI capture card**: a USB capture card, for a set-top box or console. Uses `ffmpeg`.
* **Hyperion / HyperHDR**: set its LED device to `udpraw`, host `127.0.0.1`, port `19446`,
  RGB order. Its LED count and order must match the strip; PULSE only forwards.

## LED layout

Enter the LEDs on each side, where the first one is, and which way the strip runs, all seen
from the front. "Gap at the bottom" leaves out LEDs that a TV stand takes the place of.
**Test layout** lights top red, right green, bottom blue, left yellow for 10 seconds.

## Black bars

With "Skip black bars" on, each side looks past black lines, up to 25 % into the picture, and
takes its colour from where the picture starts. A side that is black all the way to 25 % is a
dark scene: it keeps the bar it had. Subtitles inside a bar do not end it.

## Checking a PULSE ESP32 board by hand

    ESP_TV_TOKEN=... .venv/bin/python -m pulseos.ambilight_worker --test --seconds 20 --host esp32-tv.local

The token may also be given to PULSE itself as `ESP_TV_TOKEN`; one entered in Settings wins.
It is stored in `secrets.json` (mode 600), is not part of backups and is never logged.
