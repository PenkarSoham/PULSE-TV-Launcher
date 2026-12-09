# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Work out what the viewer really wants to watch.

"Search for Interstellar" is a title and is searched as written. "A good family friendly movie
for under 18s" is a description: searching that text finds nothing useful, so it is turned into
real titles first. With an AI key the model suggests titles and each one is checked against the
movie database (so nothing invented is shown). Without a key, genres are read from the words and
the open Cinemeta catalogue (or TMDB, if a key is set) supplies the best-rated matches.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher

from . import content, core
from .core import log

GENERIC = r"(?:movies?|films?|shows?|series|tv shows?|web ?series|cartoons?|anime|documentar(?:y|ies)|videos?)"
# Words that describe a wish rather than name a title.
STRONG = re.compile(
    r"\b(good|best|great|nice|decent|popular|latest|newest|recent|classic|famous|underrated|trending|worth|"
    r"family|friendly|kids?|children|child|toddlers?|teens?|clean|wholesome|safe|appropriate|"
    r"under (?:\d+|eighteen|18)|below (?:\d+|eighteen)|all ages|"
    r"recommend|suggest|suggestions?|ideas?|options?|"
    r"funny|hilarious|scary|spooky|romantic|emotional|sad|thrilling|exciting|inspiring|feel good|mind ?bending)\b")
WEAK = re.compile(  # only a wish when a generic word such as "movies" is also there
    r"\b(like|similar to|based on|about|with|starring|by|from|set in|\d{4}s?|hindi|tamil|telugu|korean|japanese|spanish|french|"
    r"bollywood|hollywood|top)\b")
SINGULAR = re.compile(r"\b(?:movie|film|show|series|cartoon|documentary|video)\b")
GENRES = [  # words -> Cinemeta genre
    (r"funny|comedy|comedies|hilarious|laugh", "Comedy"), (r"scary|horror|spooky|ghost|haunted", "Horror"),
    (r"romantic|romance|romcom|love stor", "Romance"), (r"sci-?fi|science fiction|space|futuristic|alien", "Sci-Fi"),
    (r"action|fight|superhero", "Action"), (r"animat|cartoon|anime|pixar|disney", "Animation"),
    (r"thriller|suspense|edge of", "Thriller"), (r"mystery|detective|whodunit", "Mystery"),
    (r"crime|gangster|heist", "Crime"), (r"fantasy|magic|wizard|dragon", "Fantasy"),
    (r"war\b|battle|soldier", "War"), (r"histor", "History"), (r"biograph|biopic|true story", "Biography"),
    (r"sport|football|cricket|boxing", "Sport"), (r"documentar|true crime", "Documentary"),
    (r"western|cowboy", "Western"), (r"drama|emotional|sad", "Drama"), (r"adventure|journey|quest", "Adventure"),
    (r"music|musical", "Music"), (r"family|kids?|children|toddler", "Family"),
]
FAMILY = re.compile(r"\b(family|kids?|children|child|toddlers?|under (?:\d+|eighteen)|below (?:\d+|eighteen)|"
                    r"all ages|clean|wholesome|age appropriate)\b")
UNSAFE_FOR_FAMILY = {"Horror", "Crime", "Thriller", "War", "Adult"}


def clean_title(text):
    """Strip filler so "play the movie interstellar" searches for "interstellar"."""
    t = re.sub(r"\b(?:the |a |an |that )?(?:new |latest )?" + GENERIC + r"\b", " ", text, flags=re.I)
    t = re.sub(r"\b(?:called|named|titled)\b", " ", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip(" .,'\"") or text.strip()


def looks_descriptive(text):
    """True when the words describe what to find instead of naming it."""
    t = " " + re.sub(r"[^\w\s'&:-]", " ", text.lower()) + " "
    t = re.sub(r"\s+", " ", t)
    words = t.split()
    if not words:
        return False
    strong, weak = bool(STRONG.search(t)), bool(WEAK.search(t))
    plural_generic = bool(re.search(r"\b(?:movies|films|shows|series|cartoons|documentaries|videos)\b", t))
    starts_vague = bool(re.match(r" (?:a|an|some|any|good|best) ", t))
    genre_word = any(re.search(pattern, t) for pattern, _ in GENRES)
    if re.search(r"\b(?:something|anything|recommend|suggest|what should i watch)\b", t):
        return True
    if (strong or genre_word or weak) and plural_generic:
        return True
    if (strong or genre_word) and starts_vague and (SINGULAR.search(t) or genre_word):
        return True
    return strong and len(words) >= 5 and bool(re.search(r"\b(?:for|to watch|tonight|with my|i want|i need|me a|can you)\b", t))


def parse(text):
    """Read genres, audience, kind and year hints from a description."""
    t = text.lower()
    genres = []
    for pattern, genre in GENRES:
        if re.search(pattern, t) and genre not in genres:
            genres.append(genre)
    family = bool(FAMILY.search(t))
    if family:
        genres = [g for g in genres if g not in UNSAFE_FOR_FAMILY]
        if "Family" not in genres and "Animation" not in genres:
            genres.insert(0, "Family")
    kind = "series" if re.search(r"\b(?:series|tv shows?|web ?series|shows?|episodes?)\b", t) else "movie"
    year = re.search(r"\b(19[5-9]\d|20[0-3]\d)\b", t)
    return {"genres": genres[:3], "family": family, "kind": kind, "year": int(year.group(1)) if year else None}


def extract_json(text):
    """Pull the first JSON object out of a model reply that may wrap it in prose or code fences."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            depth += (text[i] == "{") - (text[i] == "}")
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except ValueError:
                    break
        start = text.find("{", start + 1)
    return None


def _norm(title):
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def best_match(wanted, year, candidates):
    """Pick the search result that is the title asked for, or None."""
    want, best, score = _norm(wanted), None, 0.0
    for c in candidates:
        got = _norm(c["title"])
        ratio = 1.0 if got == want else SequenceMatcher(None, want, got).ratio()
        if want and (got.startswith(want) or want.startswith(got)) and min(len(got), len(want)) >= 4:
            ratio = max(ratio, 0.88)
        if year and c.get("year", "").isdigit() and abs(int(c["year"]) - int(year)) <= 1:
            ratio += 0.08
        if ratio > score:
            best, score = c, ratio
    return best if score >= 0.8 else None


# ---------- answers ----------

def _ask_for_titles(query, ask):
    watched = ", ".join(c.get("title", "") for c in core.profile()["continue"][:5] if c.get("title")) or "nothing yet"
    system = (
        "You are a film and television expert helping a viewer choose what to watch tonight. Reply with one JSON object only, "
        'shaped like {"heading": "short list title", "kind": "movie" or "series" or "any", '
        '"titles": [{"title": "official English title", "year": 2019}], "say": "one friendly sentence"}. '
        "Give 6 to 8 real, well known titles that truly fit the request, best first. Never invent a title. "
        "Only if the request mentions kids, family, children or an age under 18 must every title be suitable for all ages "
        "(G, PG or a mild PG-13) and never horror, crime or violent; otherwise suit the request exactly, whatever the audience. "
        "Respect any genre, mood, language, actor or year given. "
        "Avoid repeating what the viewer has already watched.")
    reply = ask(system, f"Request: {query}\nRegion: {core.settings.get()['region']}\nAlready watched: {watched}")
    data = extract_json(reply)
    if not isinstance(data, dict) or not isinstance(data.get("titles"), list):
        return None
    titles = [(str(t.get("title", "")).strip(), t.get("year")) for t in data["titles"] if isinstance(t, dict) and t.get("title")]
    return {"heading": str(data.get("heading") or "")[:60], "kind": data.get("kind") or "any",
            "say": str(data.get("say") or "")[:200], "titles": titles[:8]}


def _verify(titles):
    """Look each suggested title up for real; the result keeps the model's order."""
    def one(entry):
        wanted, year = entry
        try:
            return best_match(wanted, year, content.search_titles(wanted))
        except Exception as e:
            log.info("title check failed: %s", type(e).__name__)
            return None
    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(one, titles))
    seen, out = set(), []
    for item in found:
        if item and item["id"] not in seen:
            seen.add(item["id"])
            out.append(item)
    return out


def _from_catalogue(wish):
    """No AI available: best-rated titles in the wanted genres from TMDB or Cinemeta."""
    kind = "series" if wish["kind"] == "series" else "movie"
    genres = wish["genres"] or ["Family" if wish["family"] else "Drama"]
    if core.api_key("tmdb"):
        ids = {"Family": 10751, "Animation": 16, "Comedy": 35, "Romance": 10749, "Sci-Fi": 878, "Action": 28, "Adventure": 12,
               "Fantasy": 14, "Mystery": 9648, "Drama": 18, "Thriller": 53, "Horror": 27, "History": 36, "Music": 10402,
               "War": 10752, "Crime": 80, "Documentary": 99, "Western": 37}
        params = {"with_genres": ",".join(str(ids[g]) for g in genres if g in ids), "sort_by": "vote_average.desc",
                  "vote_count.gte": 400, "include_adult": "false"}
        if wish["family"] and kind == "movie":
            params.update({"certification_country": "US", "certification.lte": "PG"})
        if wish["year"]:
            params["primary_release_year" if kind == "movie" else "first_air_date_year"] = wish["year"]
        data = content.tmdb("/discover/" + ("tv" if kind == "series" else "movie"), **params) or {}
        items = [content._from_tmdb(m, "tv" if kind == "series" else "movie") for m in data.get("results", [])]
        if items:
            return content.finish(items, 10)
    metas = []
    for genre in genres[:2]:
        data = content.fetch(f"{content.CINEMETA}/{kind}/top/genre={genre}.json", ttl=12 * 3600) or {}
        metas.append(data.get("metas", []))
    pool = metas[0] if metas else []
    if len(metas) > 1:   # keep titles that carry every wanted genre when there are enough of them
        both = [m for m in pool if all(g in (m.get("genres") or []) for g in genres[:2])]
        pool = both if len(both) >= 4 else pool
    if wish["family"]:
        pool = [m for m in pool if not UNSAFE_FOR_FAMILY & set(m.get("genres") or [])]
    if wish["year"]:
        pool = [m for m in pool if str(m.get("releaseInfo", ""))[:4] == str(wish["year"])] or pool
    rated = sorted((m for m in pool if m.get("imdbRating")), key=lambda m: -float(m["imdbRating"]))
    return content.finish([content._from_cinemeta(m) for m in (rated or pool)[:14]], 10)


def spoken(label, items):
    names = [i["title"] for i in items[:4]]
    if not names:
        return ""
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"Here are some {label} you might like: {listed}."


def discover(query, ask=None):
    """Turn a description into verified titles. Returns {heading, kind, items, say} (items may be empty)."""
    wish = parse(query)
    suggestion = None
    if ask:
        try:
            suggestion = _ask_for_titles(query, ask)
        except Exception as e:
            log.info("AI title suggestion failed: %s", type(e).__name__)
    items = _verify(suggestion["titles"]) if suggestion else []
    heading = ((suggestion or {}).get("heading") or "").replace("\u2011", "-").replace("\u2013", "-").strip()
    if len(items) < 2:
        items = _from_catalogue(wish)
        heading = ""
    if wish["kind"] == "movie" and (suggestion or {}).get("kind") == "series":
        wish["kind"] = "series"
    if not heading:
        noun = "series" if wish["kind"] == "series" else "movies"
        if wish["family"]:
            heading = f"Family friendly {noun}"
        elif wish["genres"]:
            heading = f"{' and '.join(wish['genres'][:2])} {noun}"
        else:
            heading = f"Good {noun} to watch"
    noun = "series" if wish["kind"] == "series" else "movies"
    label = f"family friendly {noun}" if wish["family"] else f"{' and '.join(wish['genres'][:2]).lower()} {noun}" if wish["genres"] else noun
    installed = {a["id"] for a in core.visible_apps() if not a["hidden"]}
    for item in items:
        item["links"] = [l for l in item["links"] if l["app"] in installed]
    return {"heading": heading, "kind": wish["kind"], "items": items, "say": spoken(label, items), "ai": bool(suggestion)}
