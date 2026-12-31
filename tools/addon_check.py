#!/usr/bin/env python3
# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Check that a PULSE add-on is healthy before you pack, share or install it.

    python3 tools/addon_check.py examples/addons/demo_addon         an add-on folder
    python3 tools/addon_check.py demo_addon-1.0.0.pulseaddon        a packed add-on
    python3 tools/addon_check.py my_addon --query "bunny"           the words to search for (default: "a")
    python3 tools/addon_check.py my_addon --json                    machine-readable report (for CI)

Your PULSE is never touched: the add-on is unpacked and loaded into a throwaway web app with a throwaway data folder,
exactly as PULSE would load it, and its pages and search are called the way PULSE calls them.

Exit status: 0 healthy (warnings allowed), 1 problems found, 2 bad usage.
"""
import argparse
import importlib.metadata
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEFT_OUT = ("__pycache__", ".git", ".DS_Store", ".venv", "node_modules")   # addon_pack.py leaves these out


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, check, message):
        self.items.append({"level": level, "check": check, "message": message})

    def ok(self, check, message):
        self.add("ok", check, message)

    def warn(self, check, message):
        self.add("warn", check, message)

    def fail(self, check, message):
        self.add("fail", check, message)

    @property
    def healthy(self):
        return not any(i["level"] == "fail" for i in self.items)

    def print(self):
        marks = {"ok": "✔", "warn": "!", "fail": "✖"}
        for i in self.items:
            print(f" {marks[i['level']]} {i['check']:<16} {i['message']}")
        fails = sum(i["level"] == "fail" for i in self.items)
        warns = sum(i["level"] == "warn" for i in self.items)
        print(f"\n{'HEALTHY' if not fails else 'PROBLEMS FOUND'}: {fails} problem(s), {warns} warning(s)")


def _isolate():
    """Point PULSE at a throwaway data folder before anything of it is imported."""
    os.environ["PULSE_DATA"] = tempfile.mkdtemp(prefix="pulse-addon-check-")
    os.environ.setdefault("PULSE_PORT", "5000")
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))


def _files(code):
    return [p for p in code.rglob("*") if p.is_file() and not any(part in LEFT_OUT for part in p.relative_to(code).parts)]


def check_package(source, work, report, addons):
    """Unpack (a .pulseaddon) or copy (a folder) into `work`, with PULSE's own safety rules. Returns the code folder."""
    if source.is_file():
        try:
            addons._safe_extract(source, work)
        except addons.AddonError as e:
            report.fail("package", str(e))
            return None
        report.ok("package", f"{source.name}: {source.stat().st_size / 1024:.0f} KB, unpacks safely")
        return work
    links = [p for p in source.rglob("*") if p.is_symlink()]
    if links:
        report.fail("package", f"links are not allowed in add-ons: {links[0].relative_to(source)}")
        return None
    leftovers = sorted({part for p in source.rglob("*") for part in p.relative_to(source).parts if part in LEFT_OUT or part.endswith(".pyc")})
    files = _files(source)
    size = sum(p.stat().st_size for p in files)
    if len(files) > addons.MAX_FILES or size > addons.MAX_UNPACKED:
        report.fail("package", f"too large: {len(files)} files, {size / 2**20:.1f} MB (limits {addons.MAX_FILES} files, {addons.MAX_UNPACKED // 2**20} MB)")
        return None
    report.ok("package", f"{len(files)} files, {size / 1024:.0f} KB")
    if leftovers:
        report.warn("package", f"build leftovers present ({', '.join(leftovers)}); tools/addon_pack.py leaves them out")
    shutil.copytree(source, work, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*LEFT_OUT, "*.pyc"))
    return work


def check_manifest(code, report, addons):
    try:
        raw = json.loads((code / "manifest.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        report.fail("manifest", "manifest.json is missing")
        return None
    except ValueError as e:
        report.fail("manifest", f"manifest.json is not valid JSON: {e}")
        return None
    try:
        m = addons.validate_manifest(raw, code)
    except addons.AddonError as e:
        report.fail("manifest", str(e))
        return None
    report.ok("manifest", f"{m['name']} {m['version']} (id {m['id']}), mounted at {m['mount_prefix']}")
    if not re.fullmatch(r"\d+\.\d+\.\d+", m["version"]):
        report.warn("manifest", f'version "{m["version"]}" is not like 1.0.0; PULSE compares versions to decide on updates')
    if not m["description"]:
        report.warn("manifest", "no description: it is shown when someone installs the add-on")
    unknown = [c for c in m["capabilities"] if c not in addons.CAPABILITIES]
    if unknown:
        report.warn("manifest", f"unknown capabilities ignored by PULSE: {', '.join(unknown)} (known: {', '.join(addons.CAPABILITIES)})")
    fit = addons.compatibility(m)
    if not (m["pulse"]["min"] or m["pulse"]["max"]):
        report.warn("pulse version", 'no "pulse": {"min": ..., "max": ...} range in the manifest; users cannot be told if PULSE is too old or too new')
    elif fit["status"] == "ok":
        report.ok("pulse version", f"built for PULSE {m['pulse']['min'] or 'any'} to {m['pulse']['max'] or 'any'}; this PULSE ({fit['pulse_version']}) is inside the range")
    else:
        report.warn("pulse version", f"built for PULSE {m['pulse']['min'] or 'any'} to {m['pulse']['max'] or 'any'}; this PULSE is {fit['pulse_version']} ({fit['status']})")
    if m["keep"]:
        report.ok("keep", f"an update keeps: {', '.join(m['keep'])}")
    if m["tv_ui"] and "tv_dpad" not in m["capabilities"]:
        report.warn("manifest", '"tv_ui": true without the "tv_dpad" capability')
    if "direct_search" in m["capabilities"]:
        report.ok("manifest", f"search route {m['mount_prefix']}{m['routes']['search']}")
    return m


def check_requirements(code, report, addons):
    try:
        wanted = addons.requirements_of(code)
    except addons.AddonError as e:
        report.fail("requirements", str(e))
        return
    if not wanted:
        report.ok("requirements", "no extra Python packages")
        return
    missing = []
    for line in wanted:
        name = re.split(r"[\[<>=!~ ]", line, maxsplit=1)[0]
        try:
            importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            missing.append(name)
    report.ok("requirements", ", ".join(wanted))
    if missing:
        report.warn("requirements", f"not installed here: {', '.join(missing)} (PULSE installs them; checks below may fail without them)")


def check_load(code, m, report, addons):
    from flask import Flask
    app = Flask("addon-check")
    data_dir = Path(os.environ["PULSE_DATA"]) / "addons" / m["id"]
    started = time.time()
    try:
        addons.load_one(app, m["id"], code, data_dir)
    except Exception as e:
        report.fail("load", f"register() failed: {type(e).__name__}: {e}"[:300])
        return None
    took = time.time() - started
    (report.warn if took > 3 else report.ok)("load", f"register() mounted it in {took:.2f} s" + (" (slow: PULSE waits for it at start-up)" if took > 3 else ""))
    return app


def _scan(code, *needles):
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in _files(code) if p.suffix in (".py", ".js", ".html"))
    return {n: n in text for n in needles}


def check_pages(app, code, m, report, addons):
    client = app.test_client()
    base = f"http://127.0.0.1:{addons.core.PORT}"
    r = client.get(m["mount_prefix"] + "/", base_url=base)
    if r.status_code != 200:
        report.fail("home page", f"{m['mount_prefix']}/ answered {r.status_code}")
    else:
        report.ok("home page", f"{m['mount_prefix']}/ answers 200 ({r.content_type.split(';')[0]})")
    tile = addons.loaded[m["id"]]["tile"]
    if not tile["icon"]:
        report.warn("icon", "no tile icon (return {'app_tile': {'icon': f'{url_prefix}/static/icon.svg'}} from register)")
    elif tile["icon"].startswith(m["mount_prefix"]):
        icon = client.get(tile["icon"], base_url=base)
        (report.ok if icon.status_code == 200 else report.warn)("icon", f"{tile['icon']} answers {icon.status_code}")
    if m["tv_ui"]:
        found = _scan(code, "dpad.js", "keydown", "pulseOnBack")
        if not (found["dpad.js"] or found["keydown"]):
            report.warn("remote", 'the page neither includes /web/js/dpad.js nor handles keydown: the TV remote may do nothing')
        else:
            report.ok("remote", "uses the D-pad helper" if found["dpad.js"] else "handles the remote's keys itself")
        if not found["pulseOnBack"]:
            report.warn("remote", "no window.pulseOnBack: Back always leaves the add-on, even from a player or dialog")
    if "continue_watching" in m["capabilities"] and not _scan(code, "report_addon_watch")["report_addon_watch"]:
        report.warn("continue", 'the "continue_watching" capability is set but core.report_addon_watch() is never called')


def check_search(app, m, query, report, addons):
    """Call the search route as PULSE does and check the JSON contract. Returns the normalized results."""
    info = addons.loaded[m["id"]]
    client = app.test_client()
    base = f"http://127.0.0.1:{addons.core.PORT}"
    route = m["mount_prefix"] + m["routes"]["search"]
    started = time.time()
    r = client.get(route, query_string={"q": query}, base_url=base)
    took = time.time() - started
    data = r.get_json(silent=True)
    if r.status_code == 401 or (isinstance(data, dict) and data.get("auth_required")):
        report.warn("search", f"{route} needs a sign-in (auth_required); results could not be checked")
        if not (isinstance(data, dict) and data.get("auth_required") is True):
            report.warn("search", 'a 401 answer should carry {"auth_required": true, "error": ..., "auth_url": ...}')
        return []
    if r.status_code >= 400 or not isinstance(data, dict):
        report.fail("search", f"{route}?q={query} answered {r.status_code} {'with JSON' if isinstance(data, dict) else 'without JSON'}")
        return []
    if took > addons.SEARCH_TIMEOUT:
        report.fail("search", f"took {took:.1f} s; PULSE gives up after {addons.SEARCH_TIMEOUT} s")
    elif took > 3:
        report.warn("search", f"took {took:.1f} s; the Search screen shows the add-on's row when it answers")
    items = data.get("results")
    if data.get("ok") is False or not isinstance(items, list):
        report.fail("search", 'the answer must be {"ok": true, "results": [...]}')
        return []
    bad = [i for i, x in enumerate(items) if not isinstance(x, dict) or not x.get("title") or not x.get("id")]
    if bad:
        report.fail("search", f"result #{bad[0] + 1} has no id or title")
    kinds = {str(x.get("type")) for x in items if isinstance(x, dict)}
    if kinds - {"movie", "series"}:
        report.warn("search", f"type should be movie or series (got {', '.join(sorted(kinds - {'movie', 'series'}))})")
    no_url = sum(1 for x in items if isinstance(x, dict) and not (x.get("url") or x.get("play_url")))
    if no_url:
        report.warn("search", f"{no_url} result(s) without url/play_url: PULSE falls back to ?play=<id>")
    foreign = [x for x in items if isinstance(x, dict) and (x.get("url") or x.get("play_url"))
               and not addons._own_url(m["id"], x.get("url") or x.get("play_url"))]
    if foreign:
        report.warn("search", f"{len(foreign)} result url(s) point outside {m['mount_prefix']}/ and are replaced by ?play=<id>")
    if not items:
        report.warn("search", f'no results for "{query}"; try --query with a word your catalogue contains')
    else:
        report.ok("search", f'"{query}": {len(items)} result(s) in {took * 1000:.0f} ms, contract OK')
    if client.get(route, base_url=base).status_code >= 500:
        report.fail("search", f"{route} without ?q= crashes (500); answer 400 instead")
    # The same search through PULSE itself (hook first, else the route), as the Search screen does it.
    res = addons.search_addon(m["id"], query, app=app)
    via = "search hook" if info.get("search") else "route"
    if res["ok"]:
        report.ok("pulse search", f"PULSE's Search screen gets {len(res['results'])} playable result(s) (via the {via})")
        if info.get("search") and len(res["results"]) != len([x for x in items if isinstance(x, dict)]):
            report.warn("pulse search", "the search hook and the HTTP route return different results")
    elif not res.get("auth_required"):
        report.fail("pulse search", res.get("error", "failed"))
    return res.get("results", [])


def check_play(app, m, results, report, addons):
    client = app.test_client()
    base = f"http://127.0.0.1:{addons.core.PORT}"
    if results:
        url = results[0]["url"]
        path = url.split(f"127.0.0.1:{addons.core.PORT}", 1)[-1]
        r = client.get(path, base_url=base)
        (report.ok if r.status_code == 200 else report.fail)("play", f"{path} answers {r.status_code}")
        title = results[0]["title"]
        r = client.get(m["mount_prefix"] + "/", query_string={"play_query": title}, base_url=base)
        (report.ok if r.status_code == 200 else report.fail)("play", f"?play_query={title} answers {r.status_code}")
    else:
        report.warn("play", "no search result to try playing")


def check(source, query="a"):
    """Run every check on an add-on folder or .pulseaddon file. Returns a Report."""
    _isolate()
    from pulseos import addons
    report = Report()
    source = Path(source)
    if not source.exists():
        report.fail("package", f"{source} does not exist")
        return report
    try:
        _run(source, query, report, addons)
    finally:
        shutil.rmtree(os.environ["PULSE_DATA"], ignore_errors=True)
    return report


def _run(source, query, report, addons):
    with tempfile.TemporaryDirectory(prefix="pulse-addon-code-") as tmp:
        code = check_package(source, Path(tmp), report, addons)
        m = code and check_manifest(code, report, addons)
        if not m:
            return
        check_requirements(code, report, addons)
        app = check_load(code, m, report, addons)
        if app is None:
            return
        check_pages(app, code, m, report, addons)
        results = check_search(app, m, query, report, addons) if "direct_search" in m["capabilities"] else []
        if "direct_play" in m["capabilities"]:
            check_play(app, m, results, report, addons)
        addons.loaded.pop(m["id"], None)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check that a PULSE add-on is healthy.")
    parser.add_argument("addon", help="add-on folder or .pulseaddon file")
    parser.add_argument("--query", default="a", help='words to search for (default: "a")')
    parser.add_argument("--json", action="store_true", help="print a JSON report")
    args = parser.parse_args(argv)
    report = check(args.addon, args.query)
    if args.json:
        print(json.dumps({"healthy": report.healthy, "checks": report.items}, indent=2))
    else:
        print(f"PULSE add-on check: {args.addon}\n")
        report.print()
    return 0 if report.healthy else 1


if __name__ == "__main__":
    sys.exit(main())
