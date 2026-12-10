# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Movie, series and video data: TMDB and YouTube when keys are set, open catalogs otherwise."""
import hashlib
import html
import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, quote_plus

import requests

from . import core
from .actions import SEARCH_URLS
from .core import DATA, log

AGENT = {"User-Agent": "PulseLauncher/2.0"}
TMDB = "https://api.themoviedb.org/3"
IMAGE = "https://image.tmdb.org/t/p/"
CINEMETA = "https://v3-cinemeta.strem.io/catalog"
PROVIDERS = {"prime": (9, 119, 10), "netflix": (8, 1796)}

_memory = {}


def fetch(url, params=None, ttl=3600, as_json=True, headers=None, timeout=8):
    """GET with a memory and disk cache. Stale data is served when offline."""
    key = hashlib.sha1(json.dumps([url, params, as_json], sort_keys=True).encode()).hexdigest()
    path = DATA / "cache" / f"{key}.json"
    hit = _memory.get(key)
    if not hit and path.exists():
        try:
            hit = json.loads(path.read_text())
        except (ValueError, OSError):
            hit = None
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    try:
        r = requests.get(url, params=params, headers={**AGENT, **(headers or {})}, timeout=timeout)
        r.raise_for_status()
        value = r.json() if as_json else r.text
    except (requests.RequestException, ValueError) as e:
        # The URL may carry an API key, so only the error type is logged.
        log.warning("fetch from %s failed: %s", url.split("?")[0], type(e).__name__)
        return hit[1] if hit else None
    entry = [time.time(), value]
    _memory[key] = entry
    if len(_memory) > 300:
        _memory.pop(next(iter(_memory)))
    core.write_atomic(path, json.dumps(entry))
    return value


def prune_cache(days=7):
    for path in (DATA / "cache").glob("*"):
        if time.time() - path.stat().st_mtime > days * 86400:
            path.unlink(missing_ok=True)


def tmdb(path, ttl=6 * 3600, **params):
    key = core.api_key("tmdb")
    if not key:
        return None
    headers = {}
    if key.startswith("eyJ"):  # v4 read token
        headers["Authorization"] = f"Bearer {key}"
    else:
        params["api_key"] = key
    params.setdefault("language", core.settings.get()["language"])
    return fetch(TMDB + path, params, ttl=ttl, headers=headers)


def play_links(title, providers=()):
    q = quote_plus(title)
    order = [p for p in ("prime", "netflix") if p in providers]
    order += [p for p in ("youtube", "prime", "netflix") if p not in order]
    labels = {"youtube": "YouTube", "prime": "Prime Video", "netflix": "Netflix"}
    links = []
    for p in order:
        on = p in providers
        query = quote(title + " trailer") if p == "youtube" else q
        verb = "Watch on" if on else "Trailer on" if p == "youtube" else "Find on"
        links.append({"app": p, "label": f"{verb} {labels[p]}", "available": on,
                      "url": SEARCH_URLS[p].format(query)})
    return links


def _from_tmdb(m, kind=None):
    kind = kind or m.get("media_type") or ("tv" if "name" in m else "movie")
    title = m.get("title") or m.get("name") or ""
    return {"id": f"tmdb:{kind}:{m.get('id')}", "title": title, "type": "series" if kind == "tv" else "movie",
            "year": (m.get("release_date") or m.get("first_air_date") or "")[:4],
            "rating": round(m.get("vote_average") or 0, 1), "overview": m.get("overview", ""),
            "poster": IMAGE + "w342" + m["poster_path"] if m.get("poster_path") else "",
            "backdrop": IMAGE + "w1280" + m["backdrop_path"] if m.get("backdrop_path") else "",
            "providers": []}


def _from_cinemeta(m):
    return {"id": f"imdb:{m.get('type')}:{m.get('id')}", "title": m.get("name", ""),
            "type": "series" if m.get("type") == "series" else "movie",
            "year": str(m.get("releaseInfo") or "")[:4], "rating": m.get("imdbRating") or "",
            "overview": m.get("description", ""), "poster": m.get("poster", ""),
            "backdrop": m.get("background", ""), "providers": []}


def cinemeta(kind, catalog="top", query=None, ttl=12 * 3600):
    extra = f"/search={quote(query)}" if query else ""
    data = fetch(f"{CINEMETA}/{kind}/{catalog}{extra}.json", ttl=ttl)
    return [_from_cinemeta(m) for m in (data or {}).get("metas", [])]


def finish(items, limit=20):
    out = []
    for item in items:
        if item["title"] and item["poster"]:
            item["links"] = play_links(item["title"], item["providers"])
            out.append(item)
    return out[:limit]


def provider_rail(provider, region):
    ids = "|".join(map(str, PROVIDERS[provider]))
    items = []
    for kind in ("movie", "tv"):
        data = tmdb(f"/discover/{kind}", with_watch_providers=ids, watch_region=region,
                    sort_by="popularity.desc") or {}
        items.append([_from_tmdb(m, kind) for m in data.get("results", [])[:10]])
    mixed = [m for pair in zip(*items) for m in pair] if all(items) else sum(items, [])
    for m in mixed:
        m["providers"] = [provider]
    return mixed


def home_rails():
    region = core.settings.get()["region"]
    rails = []
    if core.api_key("tmdb"):
        trending = (tmdb("/trending/all/week") or {}).get("results", [])
        rails.append({"id": "trending", "title": "Trending this week",
                      "items": finish([_from_tmdb(m) for m in trending if m.get("media_type") in ("movie", "tv")])})
        for provider, label in (("prime", "Popular on Prime Video"), ("netflix", "Popular on Netflix")):
            rails.append({"id": provider, "title": label, "items": finish(provider_rail(provider, region))})
        top = (tmdb("/movie/top_rated", region=region) or {}).get("results", [])
        rails.append({"id": "top", "title": "Top rated movies", "items": finish([_from_tmdb(m, "movie") for m in top])})
    if not any(r["items"] for r in rails):
        rails = [{"id": "movies", "title": "Movies you may like", "items": finish(cinemeta("movie"))},
                 {"id": "series", "title": "Popular series", "items": finish(cinemeta("series"))}]
    videos = youtube_popular(region)
    if videos:
        rails.insert(1, {"id": "youtube", "title": "Trending on YouTube", "items": videos})
    return [r for r in rails if r["items"]]


# ---------- YouTube ----------

def _video(video_id, snippet):
    thumbs = snippet.get("thumbnails", {})
    return {"id": f"yt:{video_id}", "video": video_id, "title": html.unescape(snippet.get("title", "")),
            "type": "video", "year": snippet.get("publishedAt", "")[:4], "rating": "",
            "overview": snippet.get("channelTitle", ""), "providers": ["youtube"],
            "poster": (thumbs.get("medium") or thumbs.get("default") or {}).get("url", ""),
            "backdrop": (thumbs.get("high") or {}).get("url", ""),
            "links": [{"app": "youtube", "label": "Play on YouTube", "available": True, "video": video_id,
                       "url": f"https://www.youtube.com/tv#/watch?v={video_id}"}]}


def youtube_popular(region):
    key = core.api_key("youtube")
    if not key:
        return []
    data = fetch("https://www.googleapis.com/youtube/v3/videos",
                 {"part": "snippet", "chart": "mostPopular", "regionCode": region, "maxResults": 16, "key": key},
                 ttl=3 * 3600)
    return [_video(v["id"], v["snippet"]) for v in (data or {}).get("items", [])]


def youtube_search(query, limit=12):
    key = core.api_key("youtube")
    if not key:
        return []
    data = fetch("https://www.googleapis.com/youtube/v3/search",
                 {"part": "snippet", "type": "video", "q": query, "maxResults": limit, "safeSearch": "moderate",
                  "regionCode": core.settings.get()["region"], "key": key}, ttl=3600)
    return [_video(v["id"]["videoId"], v["snippet"]) for v in (data or {}).get("items", []) if v["id"].get("videoId")]


def suggestions(query):
    data = fetch("https://suggestqueries.google.com/complete/search",
                 {"client": "firefox", "ds": "yt", "q": query}, ttl=3600, timeout=4)
    return data[1][:8] if isinstance(data, list) and len(data) > 1 else []


# ---------- search ----------

def _watch_providers(item, region):
    _, kind, ident = item["id"].split(":")
    data = tmdb(f"/{kind}/{ident}/watch/providers", ttl=24 * 3600) or {}
    offer = data.get("results", {}).get(region, {})
    ids = {p["provider_id"] for k in ("flatrate", "free", "ads") for p in offer.get(k, [])}
    item["providers"] = [name for name, known in PROVIDERS.items() if ids & set(known)]
    return item


def search_titles(query):
    if core.api_key("tmdb"):
        data = tmdb("/search/multi", ttl=3600, query=query, include_adult="false") or {}
        items = [_from_tmdb(m) for m in data.get("results", []) if m.get("media_type") in ("movie", "tv")][:12]
        if items:
            region = core.settings.get()["region"]
            with ThreadPoolExecutor(6) as pool:
                items = list(pool.map(lambda m: _watch_providers(m, region), items))
            return finish(items)
    with ThreadPoolExecutor(2) as pool:
        movies, series = pool.map(lambda k: cinemeta(k, query=query, ttl=3600), ("movie", "series"))
    mixed = [m for pair in zip(movies, series) for m in pair]
    mixed += movies[len(series):] + series[len(movies):]
    return finish(mixed, 16)


def search(query):
    from . import addons
    query = query.strip()[:120]
    if not query:
        return {"query": "", "titles": [], "videos": [], "apps": [], "quick": [], "suggestions": [], "searchable_addons": []}
    with ThreadPoolExecutor(3) as pool:
        titles = pool.submit(search_titles, query)
        videos = pool.submit(youtube_search, query)
        words = pool.submit(suggestions, query)
        apps = [a for a in core.visible_apps() if not a["hidden"] and query.lower() in a["name"].lower()]
        installed = {a["id"] for a in core.visible_apps() if not a["hidden"]}
        quick = [{"app": p, "label": label, "url": SEARCH_URLS[p].format(quote(query) if p == "youtube" else quote_plus(query))}
                 for p, label in (("youtube", "YouTube"), ("prime", "Prime Video"), ("netflix", "Netflix"), ("google", "Google"))
                 if p in installed]
        # Every installed add-on that can be searched appears next to the built-in services. Its results are
        # fetched separately (/api/addons/<id>/search) so that a slow add-on never delays this answer.
        searchable = [{**a, "search_url": addons.build_url(a["id"], search=query)} for a in addons.searchable(installed)]
        quick += [{"app": a["id"], "label": a["name"], "url": a["search_url"], "addon": True} for a in searchable]
        result = {"query": query, "titles": titles.result(), "videos": videos.result(), "apps": apps,
                  "quick": quick, "suggestions": words.result(), "searchable_addons": searchable}
    # Only offer links for apps this profile actually has.
    for item in result["titles"]:
        item["links"] = [l for l in item["links"] if l["app"] in installed]
    result["has_keys"] = {"tmdb": bool(core.api_key("tmdb")), "youtube": bool(core.api_key("youtube"))}
    return result
