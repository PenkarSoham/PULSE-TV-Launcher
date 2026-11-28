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
for permission in ("RECORD_AUDIO", "MODIFY_AUDIO_SETTINGS", "VIBRATE"):
    line = f'<uses-permission android:name="android.permission.{permission}" />'
    if permission not in text:
        text = text.replace("</manifest>", f"    {line}\n</manifest>")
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
shutil.rmtree(res / "mipmap-anydpi-v26", ignore_errors=True)  # would override the PNG icons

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
