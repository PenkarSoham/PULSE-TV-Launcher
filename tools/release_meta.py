# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Work out a release from the branch being published (used by .github/workflows/release.yml).

    python3 tools/release_meta.py <branch> <run number> [notes file]

Prints tag=, title= and prerelease= lines for $GITHUB_OUTPUT and writes the release notes, which end with the
marker PULSE reads:  <!-- pulse-update: {"compulsory": ...} -->"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def version():
    text = (ROOT / "pulseos" / "__init__.py").read_text()
    m = re.search(r'^__version__ = "(\d+\.\d+\.\d+)"$', text, re.M)
    if not m:
        sys.exit("pulseos/__init__.py has no __version__ like 1.2.3")
    return m.group(1)


def meta():
    data = json.loads((ROOT / "release.json").read_text())
    if not isinstance(data.get("compulsory"), bool):
        sys.exit('release.json needs "compulsory": true or false')
    return data


def tags():
    out = subprocess.run(["git", "-C", str(ROOT), "tag", "--list"], capture_output=True, text=True, check=True).stdout
    return set(out.split())


def build(branch, run, existing):
    v = version()
    if f"v{v}" in existing:
        sys.exit(f"v{v} is already released: raise __version__ in pulseos/__init__.py first")
    if branch == "releases":
        return f"v{v}", f"PULSE {v}", False
    if branch == "debug-releases":
        return f"v{v}-debug.{run}", f"PULSE {v} debug build {run}", True
    sys.exit(f"releases are published from the releases and debug-releases branches, not {branch}")


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    branch, run = sys.argv[1], int(sys.argv[2])
    notes_file = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("notes.md")
    tag, title, pre = build(branch, run, tags())
    data = meta()
    kind = "**Compulsory update.** PULSE locks the TV until it is installed." if data["compulsory"] \
        else "Optional update: PULSE offers it and keeps working until you install it."
    notes = "\n\n".join(filter(None, [str(data.get("notes") or "").strip(), kind,
                                      f'<!-- pulse-update: {json.dumps({"compulsory": data["compulsory"]})} -->']))
    notes_file.write_text(notes + "\n")
    print(f"tag={tag}\ntitle={title}\nprerelease={'true' if pre else 'false'}")


if __name__ == "__main__":
    main()
