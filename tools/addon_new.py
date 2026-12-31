#!/usr/bin/env python3
# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Start a new PULSE add-on from the demo add-on.

    python3 tools/addon_new.py my_movies "My Movies"              -> addons/my_movies/ in this PULSE folder
    python3 tools/addon_new.py my_movies "My Movies" --dir ~/src  -> ~/src/my_movies/

An add-on in this PULSE folder's addons/ directory is loaded by PULSE itself when it starts (no packing or installing),
which is the quickest way to develop: edit, restart PULSE, try it on the TV. The addons/ directory is not part of git.
Then check it with tools/addon_check.py and pack it with tools/addon_pack.py. See docs/ADDONS.md.
"""
import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _pulse_version():
    m = re.search(r'^__version__ = "([\d.]+)"', (ROOT / "pulseos" / "__init__.py").read_text(), re.M)
    return m.group(1) if m else "2.5.0"
TEMPLATE = ROOT / "examples" / "addons" / "demo_addon"
ID = re.compile(r"[a-z][a-z0-9_-]{1,39}")


def create(addon_id, name, target_dir=None):
    if not ID.fullmatch(addon_id):
        raise SystemExit("The id must be 2-40 lowercase letters, digits, - or _, starting with a letter")
    target = Path(target_dir or ROOT / "addons").expanduser() / addon_id
    if target.exists():
        raise SystemExit(f"{target} already exists")
    shutil.copytree(TEMPLATE, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    manifest.update({
        "id": addon_id, "name": name, "version": "0.1.0", "description": f"{name}, a PULSE add-on.", "author": "",
        "mount_prefix": f"/addon/{addon_id}", "data_subdir": f"addons/{addon_id}",
        "pulse": {"min": _pulse_version().rsplit(".", 1)[0] + ".0", "max": ""}, "keep": [],
        "app_tile": {**manifest["app_tile"], "id": addon_id, "name": name[:40]},
    })
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    for page in (target / "static" / "index.html",):
        page.write_text(page.read_text(encoding="utf-8").replace("Demo Add-on", name), encoding="utf-8")
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description="Start a new PULSE add-on from the demo add-on.")
    parser.add_argument("id", help="add-on id: lowercase letters, digits, - or _ (e.g. my_movies)")
    parser.add_argument("name", help='name on the TV (e.g. "My Movies")')
    parser.add_argument("--dir", help="where to create it (default: addons/ in this PULSE folder, loaded by PULSE on start)")
    args = parser.parse_args(argv)
    target = create(args.id, args.name, args.dir)
    print(f"created {target}\n\nnext:\n  edit catalog.json, addon.py and static/\n"
          f"  python3 tools/addon_check.py {target}\n  python3 tools/addon_pack.py {target}\n"
          + ("  restart PULSE to load it from addons/\n" if not args.dir else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
