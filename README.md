# PULSE TV Launcher

A TV launcher for Raspberry Pi, driven by your TV remote, your phone or your voice. Powered by ONIX.

Created by **Soham Penkar**. Open source under the [Apache License 2.0](#licence-and-credit).

![Home screen](docs/screenshots/home.jpg)

## Screenshots

| Night scene | Control panel |
|---|---|
| ![Night scene](docs/screenshots/home-night.jpg) | ![Control panel](docs/screenshots/control-panel.jpg) |

| Settings | Apps |
|---|---|
| ![Settings](docs/screenshots/settings.jpg) | ![All apps](docs/screenshots/apps.jpg) |

![Power menu](docs/screenshots/power.jpg)

### Phone remote

<p>
  <img src="docs/screenshots/phone-remote.jpg" alt="Phone remote buttons" width="260">
  <img src="docs/screenshots/phone-apps.jpg" alt="Phone remote apps and search" width="260">
  <img src="docs/screenshots/phone-settings.jpg" alt="Phone remote settings" width="260">
</p>

## Features

- **Home screen** with five layered scenes or a classic grid, glass clock, resizable dock, widgets, continue watching, recent apps and movie suggestions.
- **Search** across Prime Video, YouTube, Netflix, Google and your apps.
- **HDMI-CEC** remote support with a button mapper (1x / 2x / 3x press), air mouse and spatial navigation.
- **Control panel** over any app: volume, Wi-Fi, Bluetooth, sleep timer, inputs, recent apps, keyboard, power.
- **PULSE Agent**: common commands run instantly and offline; an AI model handles the rest.
- **Phone remote**: web app and Android APK built by GitHub Actions.
- **Ambient mode** fades between aurora colours, scenes and your ambient photos. Only pictures in `~/.local/share/pulse/ambient` are used; add them with **Add an ambient photo** in the phone app and remove them in **Settings > Appearance > Ambient photos**.
- **Cast** a photo or video from the phone. It is shown once and deleted from the TV box when you close it (or when the video ends); casts are never used as backgrounds.
- **Safety**: integrity check after power loss, and update prompts with a progress screen.

## TV backlight

PULSE can make an LED strip behind the TV follow the picture, over UDP: WLED, DDP, E1.31, raw RGB or the
PULSE ESP32 board, with black bars skipped. See [docs/AMBILIGHT.md](docs/AMBILIGHT.md).

## Requirements

- Raspberry Pi 5 with Raspberry Pi OS with desktop (Trixie). This is what PULSE is tested on. Raspberry Pi 4 and Bookworm are expected to work but have not been tested.
- The official power supply for your Pi. A weak supply causes stutter and crashes.
- A TV with HDMI-CEC switched on (called Anynet+, Bravia Sync, SimpLink or similar) to use the TV remote. A phone or keyboard also works.
- An internet connection.

## Installation

### 1. Prepare the Pi

Flash **Raspberry Pi OS with desktop** with Raspberry Pi Imager, boot it and connect to your network. Then open a terminal (on the Pi or over SSH), run `sudo raspi-config` and set:

| Setting | Value |
|---|---|
| System Options > Boot / Auto Login | Desktop, logged in automatically |
| Advanced Options > Wayland | X11 |

### 2. Install PULSE

```sh
sudo apt update && sudo apt install -y git
git clone https://github.com/PenkarSoham/PULSE-TV-Launcher.git pulse_app
cd pulse_app
./install.sh
sudo reboot
```

Run the installer as your normal user, not with `sudo`; it asks for your password when it needs it. It adds system packages, a Python environment in `.venv`, an autostart entry, and a small root helper (`/usr/local/sbin/pulse-helper`) that may only shut down, reboot, update and repair. `./install.sh --no-apt` skips the system packages.

### 3. First start

PULSE opens after the reboot, and a setup assistant asks for your language, profile, look and location. To start it without rebooting, run `./run.sh` in a desktop session.

### Update

PULSE checks this repository's GitHub releases and downloads a new version by itself. Optional updates are offered and can
wait; a compulsory update locks the TV until it is installed. Choose **Stable** or **Debug** releases in
**Settings > Updates > Update channel**, or install from **Settings > Updates > PULSE app** or the phone app.
Branches, publishing and compulsory updates are explained in [docs/RELEASES.md](docs/RELEASES.md).

To update by hand:

```sh
cd ~/pulse_app
git fetch --tags
git checkout v2.1.0   # the release you want
./install.sh
sudo reboot
```

### Uninstall

```sh
cd ~/pulse_app
./uninstall.sh          # keeps your settings
./uninstall.sh --purge  # also deletes settings and paired phones
```

Then delete the `pulse_app` folder.

## API keys (optional)

Add them on the TV (**Settings > Agent**), in the phone app, or in `.env`.

| Key | Without it | With it | Get it |
|---|---|---|---|
| TMDB | Suggestions and search from the open Cinemeta catalog | Trending, Prime and Netflix rows, where each title streams in your region | themoviedb.org |
| YouTube Data API v3 | "Search inside YouTube" links | Videos in search and on Home; "play ... on YouTube" starts the first result | console.cloud.google.com |
| Groq | Built-in commands only | Free-form questions, screen description, voice from the phone | console.groq.com |

Netflix, Prime Video and other services need your own account; sign in once inside each app. PULSE opens their websites and uses no private APIs.

## Remote

| Button | Press | Action |
|---|---|---|
| Home / Root menu | once / twice / three times | Home / Recent apps / Control panel |
| Menu, Green, Info | once | Control panel |
| Red | once | Search |
| Yellow | once | Recent apps |
| Blue | once | Air mouse on or off |
| Guide | once | TV inputs |
| Eject | once | On-screen keyboard |
| OK | hold | Options for the selected app, card or widget |

Remotes differ. Use **Settings > Remote > Change a button** to assign any button.

The mouse pointer is hidden while PULSE is on. To use a mouse or trackpad, turn on **Settings > Remote > Show mouse pointer**.

## Phone remote

**Android APK:** download it from this repository's **Releases** page when a release is available. GitHub Actions builds it: each run of **Actions > Android remote APK** keeps it as the `pulse-remote-apk` artifact (you must be signed in to GitHub), and every release includes it (rebuilt only when the phone app changed).

By default the APK is a debug build, signed with a new key on each run, so updating means uninstalling first. For installable updates add these repository secrets:

```sh
keytool -genkeypair -keystore pulse.keystore -alias pulse -keyalg RSA -keysize 2048 -validity 10000
base64 -w0 pulse.keystore   # -> ANDROID_KEYSTORE_BASE64
# also set ANDROID_KEYSTORE_PASSWORD, ANDROID_KEY_ALIAS, ANDROID_KEY_PASSWORD
```

Keep the keystore private and backed up.

**No APK:** open `http://<pi-address>:5000/remote/` in any phone browser (voice input needs the APK).

**Pairing:** on the TV choose **Settings > Phone remote > Pair a phone** and enter the address and code.

## What the phone app adds in 2.1

Hold OK for a long press (app menus, Continue Watching options); the microphone pauses PULSE's voice while you talk; the Agent tab shows
Listening / Thinking / Speaking and the titles the agent found as posters you can tap; Settings has the voice (male or female), captions and
the listening light; and **Settings → Add-ons → Send an add-on to the TV**. The Android app carries its own copy of the screen, so it needs the
new build (version 2.3.0). The same remote in a phone browser at `http://<TV address>:5000/remote/` always matches the TV.

## Voice, listening light and captions

- **Natural voices.** The agent speaks with an offline neural voice (Piper), male or female, chosen in **Settings → Agent → Voice**. A voice
  that is missing can be downloaded there (about 60 MB each). If it is not available, the online or the robot voice takes over. See
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the voice licences (the male voice is non-commercial).
- **It stops when you talk.** While you speak into the phone app, the TV microphone or the wake word, PULSE pauses its voice and carries
  on once you have finished. A phone that disappears cannot leave it silent: the pause lapses after 20 seconds.
- **Edge light.** A thin light runs round the screen edges: blue while it listens, a violet chase while it thinks, soft white while it
  speaks. It also shows over YouTube, Netflix and other apps. Thickness and on/off are in Settings → Agent (about 2 cm by default).
- **Captions.** The reply appears at the bottom of the screen, with the sentence being spoken highlighted.

### Smart search

"Find me a good family friendly movie" is a description, not a title, so PULSE does not search those words. With a Groq key the model
suggests real titles and each one is checked against TMDB or Cinemeta before it is shown, so nothing invented appears. Without a key,
genres and age hints are read from the words and the best-rated matches from the catalogue are shown. A real title such as
"search for Interstellar" is still searched exactly as written.

## Add-ons

Other people's apps can be installed as `.pulseaddon` files and appear on Home like any other app. See [docs/ADDONS.md](docs/ADDONS.md)
for the format. Install from **Settings → Add-ons** (files in Downloads, on a USB stick, or sent from the phone app), or in a terminal with
`.venv/bin/python -m pulseos.addons install my.pulseaddon`. **An add-on is a program that runs with PULSE's rights: install only ones
you trust.** Installing always asks on the TV first.

PULSE's Search screen also searches inside add-ons that support it, and a newer version of an installed add-on replaces it with a fresh
copy. To make your own, start from the [demo add-on](examples/addons/demo_addon) and the tools in `tools/`: `addon_new.py` creates one,
`addon_check.py` checks that it is healthy and `addon_pack.py` packs it. [docs/ADDONS.md](docs/ADDONS.md) explains the whole workflow.

## Agent examples

"open netflix" · "search for Dune on Prime Video" · "play lofi on YouTube" · "volume 30" · "forward 2 minutes" · "sleep timer 45 minutes" · "turn off the TV" · "remind me to stretch in 20 minutes" · "remember that I like cricket" · "movie time" · "good night" · "what's on the screen?" · "shut down" (asks first)

Routines ("movie time", "good night") are editable in `~/.local/share/pulse/agent.json`.

For a hands-free wake word with a USB microphone: `.venv/bin/pip install -r requirements-voice.txt`, put a [Vosk model](https://alphacephei.com/vosk/models) in `~/.local/share/pulse/model/`, and turn on **Wake word**.

## Power loss and updates

PULSE marks a session as cleanly closed only when you use **its own Shut down or Restart** (TV, remote or phone). After any other kind of shutdown, the next start shows a warning and checks the filesystem state, disk log, free space, power supply, package database, PULSE files, services and the checksum of every installed system file. **Repair** reinstalls damaged packages and schedules a disk check.

When Raspberry Pi OS has updates, PULSE asks at startup whether to install now or later. Installation runs as its own system service with a progress screen.

## Compared with tvOS Launcher

Feature ideas come from [techgenius1/tvOS-Launcher](https://github.com/techgenius1/tvOS-Launcher), an Android TV launcher. PULSE is an independent implementation for Linux.

| Their feature | In PULSE |
|---|---|
| Night scenes, depth wallpapers, clock styles, classic grid, dock sizing | Yes, with original scene artwork |
| App rename, icon editor, move, hide, info, uninstall, reset | Yes |
| Weather, prayer, football, cricket, news, most watched, top titles | Yes |
| Universal search with voice | Yes (TV voice needs a microphone) |
| Custom, folder-shuffle and Reddit wallpapers | Yes (Reddit often refuses anonymous requests) |
| Continue watching | Recorded from what plays inside PULSE |
| Control panel, recent apps, button mapper, volume hold modes | Yes, through CEC |
| TV inputs, caffeine mode, screensaver | Yes (inputs through CEC) |
| Profiles, backup, setup assistant, 17 languages with RTL | Yes; main labels are translated, detailed settings text is English |
| Presentation mode | Cast from the phone |
| Local ADB setup, debloater, Android permissions and APK updater | Not applicable to Raspberry Pi OS; replaced by apt and git updates |

## Security

- The API needs a token. Only the TV's own browser gets the local one; phones pair with a one-time code and can be removed in Settings.
- Requests with unexpected `Host` headers are rejected, and cross-origin access is limited to the phone app.
- Traffic is plain HTTP for use on a trusted home network. **Do not expose port 5000 to the internet.**
- API keys are stored in `~/.local/share/pulse/secrets.json` (owner-only) and are not part of backups.

## Troubleshooting

| Problem | Try |
|---|---|
| TV remote does nothing | Enable CEC on the TV. See **Settings > Remote** for status and the last button received. Close other CEC programs such as Kodi. |
| Logs | `~/.local/share/pulse/pulse.log` |
| Update button says to run the installer | `./install.sh` |
| Prime or Netflix will not play | `sudo apt install libwidevinecdm0` |
| Browser does not start | Close other Chromium windows, then start PULSE again |

## Development

```sh
.venv/bin/python app.py --no-browser --no-cec     # server only
.venv/bin/python -m unittest discover -s tests -v
python3 tools/make_scenes.py                      # rebuild scene artwork
```

The Pi's graphics chip cannot blur behind panels at 60 frames per second. In the TV interface, avoid `backdrop-filter` and `filter`, and animate only `transform`, `opacity` and colour.

## Contributing

Issues and pull requests are welcome. Contributions you submit are licensed under the Apache License 2.0, as section 5 of the licence describes. Please run the tests first.

## Licence and credit

Copyright 2026 Soham Penkar. PULSE TV Launcher is licensed under the [Apache License 2.0](LICENSE).

You may use, change and share it, including commercially. If you share PULSE or anything built from it, the licence requires you to:

1. include a copy of [LICENSE](LICENSE);
2. keep the copyright notices in the source files;
3. pass on the attribution in [NOTICE](NOTICE), in a NOTICE file, in your documentation, or where your product shows such notices;
4. state clearly which files you changed.

The licence does not let you use the PULSE or ONIX names and logos as your own brand. Saying where your version comes from is fine, for example:

> Based on [PULSE TV Launcher](https://github.com/PenkarSoham/PULSE-TV-Launcher) by Soham Penkar.

## Third-party material

- The [Inter](https://rsms.me/inter/) typeface (SIL Open Font License) and icon shapes from [Lucide](https://lucide.dev/) (ISC): see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- App logos in `static/icons` are not covered by the Apache License.
- Data: [TMDB](https://www.themoviedb.org/) (this product uses the TMDB API but is not endorsed or certified by TMDB), Cinemeta, Open-Meteo, MET Norway, wttr.in, Aladhan, ESPN, Google News.
- All product names and logos belong to their owners. PULSE TV Launcher is not affiliated with or endorsed by Google, YouTube, Amazon, Netflix, Apple or any other service shown.
