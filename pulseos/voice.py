# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Natural offline voices for the PULSE Agent (Piper), with a male and a female choice.

Nothing is sent anywhere: the voice model runs on the Pi. One model is kept in memory at a time
(about 300 MB), and it is loaded the first time the agent speaks. A voice that has not been
downloaded yet is reported as missing, and the agent falls back to the online or robot voice.
"""
import json
import os
import threading

import requests

from . import core
from .core import DATA, events, log

DIR = DATA / "voices"
BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/"
# gender -> (model name, person, folder on the download server). Ryan is male, Lessac is female.
VOICES = {
    "male": ("en_US-ryan-medium", "Ryan", "ryan/medium"),
    "female": ("en_US-lessac-medium", "Lessac", "lessac/medium"),
}
MIN_MODEL_BYTES = 5_000_000

_lock = threading.Lock()
_loaded = {"gender": None, "voice": None}
_download = {"gender": None, "done": 0, "total": 0, "error": ""}


def _piper_class():
    try:
        from piper_tts import PiperVoice  # newer name of the package
    except ImportError:
        from piper import PiperVoice
    return PiperVoice


def engine_installed():
    try:
        _piper_class()
        return True
    except ImportError:
        return False


def model_files(gender):
    name = VOICES[gender][0]
    return DIR / f"{name}.onnx", DIR / f"{name}.onnx.json"


def installed(gender):
    model, config = model_files(gender)
    return model.is_file() and model.stat().st_size > MIN_MODEL_BYTES and config.is_file()


def available(gender):
    return engine_installed() and installed(gender)


def status():
    return {"engine": engine_installed(), "download": dict(_download),
            "voices": {g: {"person": v[1], "installed": installed(g)} for g, v in VOICES.items()}}


def _load(gender):
    with _lock:
        if _loaded["gender"] != gender:
            _loaded.update(gender=None, voice=None)   # free the other voice first
            model, config = model_files(gender)
            _loaded.update(voice=_piper_class().load(str(model), config_path=str(config)), gender=gender)
            log.info("loaded %s voice %s", gender, VOICES[gender][1])
        return _loaded["voice"]


def synthesise(gender, text):
    """Return (sample_rate, 16-bit mono PCM bytes) for one short piece of text, or None."""
    if gender not in VOICES or not available(gender):
        return None
    try:
        voice = _load(gender)
        rate, parts = 22050, []
        for chunk in voice.synthesize(text):
            rate = chunk.sample_rate
            parts.append(chunk.audio_int16_bytes)
        return (rate, b"".join(parts)) if parts else None
    except Exception as e:
        log.warning("natural voice failed: %s", type(e).__name__)
        return None


def warm(gender):
    """Load the model ahead of the first sentence so that the first word is quick."""
    if available(gender):
        try:
            _load(gender)
        except Exception as e:
            log.warning("could not warm the voice: %s", type(e).__name__)


def unload():
    with _lock:
        _loaded.update(gender=None, voice=None)


# ---------- download (started from Settings) ----------

def download(gender):
    """Fetch one voice in the background. Progress is in status() and on the event bus."""
    if gender not in VOICES or _download["gender"] and _download["done"] < _download["total"] and not _download["error"]:
        return False

    def work():
        name, person, folder = VOICES[gender]
        _download.update(gender=gender, done=0, total=1, error="")
        try:
            DIR.mkdir(parents=True, exist_ok=True)
            targets = [(f"{BASE}{folder}/{name}.onnx.json", model_files(gender)[1]),
                       (f"{BASE}{folder}/{name}.onnx", model_files(gender)[0])]
            sizes = []
            for url, _ in targets:
                head = requests.head(url, allow_redirects=True, timeout=20)
                head.raise_for_status()
                sizes.append(int(head.headers.get("content-length", 0)))
            _download["total"] = max(1, sum(sizes))
            for url, dest in targets:
                part = dest.with_name(dest.name + ".part")
                with requests.get(url, stream=True, timeout=30) as r, open(part, "wb") as f:
                    r.raise_for_status()
                    for block in r.iter_content(1 << 20):
                        f.write(block)
                        _download["done"] += len(block)
                os.replace(part, dest)
            json.loads(model_files(gender)[1].read_text())   # must be valid
            if not installed(gender):
                raise ValueError("the downloaded voice is incomplete")
            _download.update(done=_download["total"])
            events.push("toast", text=f"{person} voice is ready", title="PULSE")
        except Exception as e:
            _download["error"] = type(e).__name__
            log.warning("voice download failed: %s", e)
            events.push("toast", text=f"Could not download the {person} voice. Check the internet connection.", title="PULSE")
        finally:
            events.push("settings")

    core.spawn(work, name="voice-download")
    return True
