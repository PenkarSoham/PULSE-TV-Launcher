#!/usr/bin/env python3
# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Pack an add-on folder into a .pulseaddon file that PULSE can install.

    python3 tools/addon_pack.py examples/addons/demo_addon               -> ./demo_addon-1.0.0.pulseaddon
    python3 tools/addon_pack.py my_addon -o dist/                        into another folder
    python3 tools/addon_pack.py my_addon --query bunny                   words for the health check's search
    python3 tools/addon_pack.py my_addon --no-check                      skip the health check (not recommended)

The health check (tools/addon_check.py) runs first and a failing add-on is not packed. Build leftovers
(__pycache__, *.pyc, .git, .venv, node_modules, .DS_Store) are left out. The file name carries the version:
installing a file with a higher version on a TV that has the add-on updates it (fresh copy, old data deleted).
"""
import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import addon_check  # noqa: E402

FIXED_TIME = (2026, 1, 1, 0, 0, 0)       # the same folder always gives the same file


def pack(folder, out_dir=".", check=True, query="a"):
    """Write <id>-<version>.pulseaddon from `folder`. Returns (path, report or None). Raises SystemExit on problems."""
    folder = Path(folder).resolve()
    if not (folder / "manifest.json").is_file():
        raise SystemExit(f"{folder} has no manifest.json")
    report = None
    if check:
        report = addon_check.check(folder, query)
        if not report.healthy:
            report.print()
            raise SystemExit("The add-on has problems; fix them before packing (or use --no-check).")
    addon_check._isolate()
    from pulseos import addons
    try:
        m = addons.validate_manifest(json.loads((folder / "manifest.json").read_text(encoding="utf-8")), folder)
    except (addons.AddonError, ValueError) as e:
        raise SystemExit(f"manifest.json: {e}")
    files = sorted(p for p in addon_check._files(folder) if p.suffix != ".pyc" and not p.name.endswith(".pulseaddon"))
    if any(p.is_symlink() for p in files):
        raise SystemExit("links are not allowed in add-ons")
    out = Path(out_dir) / f"{m['id']}-{m['version']}.pulseaddon"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files:
            info = zipfile.ZipInfo(p.relative_to(folder).as_posix(), FIXED_TIME)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, p.read_bytes())
    if out.stat().st_size > addons.MAX_PACKAGE:
        out.unlink()
        raise SystemExit(f"the package is larger than {addons.MAX_PACKAGE // 2**20} MB")
    try:
        addons.inspect_package(out)          # read it back the way PULSE will when installing
    except addons.AddonError as e:
        out.unlink()
        raise SystemExit(f"the packed file would be refused by PULSE: {e}")
    return out, report


def main(argv=None):
    parser = argparse.ArgumentParser(description="Pack a PULSE add-on folder into a .pulseaddon file.")
    parser.add_argument("folder", help="the add-on folder (with manifest.json)")
    parser.add_argument("-o", "--out", default=".", help="folder for the .pulseaddon file (default: here)")
    parser.add_argument("--query", default="a", help="words for the health check's search")
    parser.add_argument("--no-check", action="store_true", help="do not run the health check first")
    args = parser.parse_args(argv)
    out, report = pack(args.folder, args.out, not args.no_check, args.query)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    if report:
        warnings = sum(i["level"] == "warn" for i in report.items)
        print(f"health check passed ({warnings} warning(s); run tools/addon_check.py to see them)")
    print(f"packed {out} ({out.stat().st_size / 1024:.0f} KB)\nsha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
