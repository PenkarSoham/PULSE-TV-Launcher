# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Wallpaper sources: built-in scenes, local and USB folders, and Reddit.

A file named photo.fg.png next to photo.jpg is drawn in front of the clock.
"""
import getpass
import hashlib
import random
import re
import time
from pathlib import Path
from urllib.parse import quote

from . import core
from .content import fetch
from .core import DATA

SCENES = ["night", "golden", "waterline", "fog", "rainforest"]
IMAGES = (".jpg", ".jpeg", ".png", ".webp")
VIDEOS = (".mp4", ".webm", ".mkv", ".mov")
AMBIENT = DATA / "ambient"     # the only pictures ambient mode shows
CASTS = DATA / "casts"         # pictures and videos from the phone, shown once and then deleted
ICONS = IMAGES + (".ico", ".svg")


def roots():
    home = Path.home()
    found = [DATA / "wallpapers", home / "Pictures", home / "Downloads"]
    for base in (Path("/media") / getpass.getuser(), Path("/media/usb"), Path("/mnt")):
        if base.is_dir():
            found.append(base)
    return [f for f in found if f.is_dir()]


def allowed(path):
    """Resolve a path and require it to be an image inside an allowed folder."""
    try:
        p = Path(path).resolve(strict=True)
    except (OSError, TypeError, ValueError, RuntimeError):
        return None
    if p.suffix.lower() not in ICONS or not p.is_file():
        return None
    return p if any(p.is_relative_to(r.resolve()) for r in roots()) else None


def library(extensions=IMAGES, limit=300):
    out = []
    for root in roots():
        for depth in ("*", "*/*", "*/*/*"):
            for p in root.glob(depth):
                if p.suffix.lower() in extensions and not p.name.startswith(".") and not p.stem.endswith(".fg"):
                    out.append({"path": str(p), "name": p.name, "folder": str(p.parent), "url": file_url(p)})
                    if len(out) >= limit:
                        return out
    return out


def ambient_photos():
    """Pictures in the ambient folder (added from the phone app, or copied into it), by name."""
    try:
        files = sorted(p for p in AMBIENT.iterdir()
                       if p.is_file() and p.suffix.lower() in IMAGES and not p.name.startswith("."))
    except OSError:
        return []
    return [{"name": p.name, "url": f"/media/ambient/{quote(p.name)}"} for p in files]


def clear_casts(keep="", older_than=0):
    """Delete what the phone sent to show on the TV: a cast is never kept, nor used as a background."""
    now = time.time()
    # Before casts had their own folder they were saved in uploads/, next to staged add-ons.
    legacy = [p for p in (DATA / "uploads").glob("*") if p.suffix.lower() in IMAGES + VIDEOS]
    for p in list(CASTS.glob("*")) + legacy:
        try:
            if p.is_file() and p.name != keep and now - p.stat().st_mtime >= older_than:
                p.unlink()
        except OSError:
            pass


def file_url(path):
    return f"/media/file?path={quote(str(path))}"


def reddit(subreddits):
    images = []
    for sub in subreddits[:5]:
        if not re.fullmatch(r"[A-Za-z0-9_]{2,30}", sub):
            continue
        data = fetch(f"https://www.reddit.com/r/{sub}/hot.json", {"limit": 50, "raw_json": 1}, ttl=1800,
                     headers={"User-Agent": "linux:pulse-launcher:2.0"})
        for child in (data or {}).get("data", {}).get("children", []):
            post = child.get("data", {})
            url = post.get("url", "")
            if not post.get("over_18") and url.lower().split("?")[0].endswith(IMAGES) and url.startswith("https://"):
                images.append(url)
        if not images:  # Reddit often refuses anonymous JSON but still serves the feed.
            feed = fetch(f"https://www.reddit.com/r/{sub}/.rss", ttl=1800, as_json=False,
                         headers={"User-Agent": "linux:pulse-launcher:2.0"}) or ""
            images += re.findall(r"https://i\.redd\.it/[A-Za-z0-9]+\.(?:jpg|jpeg|png)", feed)
    return sorted(set(images))


_skip = 0


def next_wallpaper():
    global _skip
    _skip += 1


def current():
    s = core.settings.get()
    w = s["wallpaper"]
    interval = max(1, min(60, int(w.get("interval", 10)))) * 60
    tick = int(time.time() // interval) + _skip
    mode = w.get("mode", "scene")
    choices = []
    if mode == "custom":
        choices = [p for p in map(allowed, w.get("files", [])) if p]
    elif mode == "folder" and w.get("folder"):
        folder = Path(w["folder"])
        if folder.is_dir():
            choices = [p for p in (allowed(f) for f in sorted(folder.iterdir()) if f.suffix.lower() in IMAGES
                                   and not f.stem.endswith(".fg")) if p]
            random.Random(hashlib.sha1(str(folder).encode()).hexdigest()).shuffle(choices)
    elif mode == "reddit":
        urls = reddit(w.get("subreddits", []))
        if urls:
            return {"type": "image", "background": urls[tick % len(urls)], "foreground": "", "message": ""}
    if choices:
        p = choices[tick % len(choices)]
        front = allowed(p.with_name(p.stem + ".fg.png"))
        return {"type": "image", "background": file_url(p), "foreground": file_url(front) if front else "", "message": ""}
    scene = SCENES[tick % len(SCENES)] if s["scene_cycle"] else s["scene"]
    scene = scene if scene in SCENES else "night"
    return {"type": "scene", "scene": scene, "background": f"/web/scenes/{scene}.svg",
            "foreground": f"/web/scenes/{scene}.fg.svg",
            "message": "" if mode == "scene" else "No wallpaper found for this source; showing a scene."}
