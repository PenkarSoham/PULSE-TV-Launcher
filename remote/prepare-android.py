# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Adjust the generated Android project: permissions, icon, version and (optionally) release signing.

Run in CI after `npx cap add android`. Idempotent.
"""
import os
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ANDROID = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "android"

manifest = ANDROID / "app/src/main/AndroidManifest.xml"
text = manifest.read_text()
for permission in ("CAMERA", "RECORD_AUDIO", "MODIFY_AUDIO_SETTINGS", "VIBRATE"):
    line = f'<uses-permission android:name="android.permission.{permission}" />'
    if permission not in text:
        text = text.replace("</manifest>", f"    {line}\n</manifest>")
if "android.hardware.camera" not in text:  # only used to scan the TV's QR code; phones without one can still install
    text = text.replace("</manifest>", '    <uses-feature android:name="android.hardware.camera" android:required="false" />\n</manifest>')
if "usesCleartextTraffic" not in text:  # the TV is reached over plain HTTP on the local network
    text = text.replace("<application", '<application android:usesCleartextTraffic="true"', 1)
manifest.write_text(text)

# Ready-made PNGs, so the build needs no image tools.
res = ANDROID / "app/src/main/res"
icons = sorted((HERE / "icons").glob("mipmap-*/ic_launcher.png"))
if not icons:
    raise SystemExit("no icons found in remote/icons")
for icon in icons:
    folder = res / icon.parent.name
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("ic_launcher.png", "ic_launcher_round.png"):
        shutil.copyfile(icon, folder / name)

# Android 8 and newer: an adaptive icon, so the launcher can cut its own shape without shrinking or shifting the logo.
for front in sorted((HERE / "icons").glob("mipmap-*/ic_launcher_foreground.png")):
    shutil.copyfile(front, res / front.parent.name / front.name)
(res / "values").mkdir(parents=True, exist_ok=True)
(res / "values/ic_launcher_background.xml").write_text(
    '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="ic_launcher_background">#0b0e14</color>\n</resources>\n')
(res / "mipmap-anydpi-v26").mkdir(parents=True, exist_ok=True)
for name in ("ic_launcher.xml", "ic_launcher_round.xml"):
    (res / "mipmap-anydpi-v26" / name).write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <background android:drawable="@color/ic_launcher_background"/>\n'
        '    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>\n</adaptive-icon>\n')

gradle = ANDROID / "app/build.gradle"
text = gradle.read_text()
run = os.environ.get("GITHUB_RUN_NUMBER", "1")
text = re.sub(r"versionCode \d+", f"versionCode {int(run)}", text)
text = re.sub(r'versionName "[^"]*"', f'versionName "2.0.{int(run)}"', text)
if os.environ.get("ANDROID_KEYSTORE_FILE") and "signingConfigs" not in text:
    signing = """
    signingConfigs {
        release {
            storeFile file(System.getenv("ANDROID_KEYSTORE_FILE"))
            storePassword System.getenv("ANDROID_KEYSTORE_PASSWORD")
            keyAlias System.getenv("ANDROID_KEY_ALIAS")
            keyPassword System.getenv("ANDROID_KEY_PASSWORD")
        }
    }
    buildTypes {
        release {
            signingConfig signingConfigs.release
"""
    text, count = re.subn(r"\n    buildTypes \{\n        release \{\n", signing, text, count=1)
    if not count:
        raise SystemExit("could not add the signing config to build.gradle")
gradle.write_text(text)
print("Android project prepared")
