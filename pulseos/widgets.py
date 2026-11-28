# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Home screen widgets. All sources work without an API key."""
import time
import xml.etree.ElementTree as ET
from datetime import datetime

from . import content, core
from .content import fetch

WMO = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Cloudy", 45: "Fog", 48: "Fog", 51: "Light drizzle",
       53: "Drizzle", 55: "Heavy drizzle", 61: "Light rain", 63: "Rain", 65: "Heavy rain", 71: "Light snow",
       73: "Snow", 75: "Heavy snow", 80: "Showers", 81: "Showers", 82: "Heavy showers", 95: "Thunderstorm",
       96: "Thunderstorm", 99: "Thunderstorm"}
_line = ""
PRAYERS = ("Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha")


def geocode(name):
    data = fetch("https://geocoding-api.open-meteo.com/v1/search", {"name": name, "count": 10}, ttl=86400)
    return [{"name": r["name"], "lat": r["latitude"], "lon": r["longitude"], "country": r.get("country_code", ""),
             "label": ", ".join(filter(None, [r["name"], r.get("admin1"), r.get("country")]))}
            for r in (data or {}).get("results", [])]


def _open_meteo(loc):
    d = fetch("https://api.open-meteo.com/v1/forecast", {
        "latitude": loc["lat"], "longitude": loc["lon"], "current": "temperature_2m,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min", "timezone": "auto", "forecast_days": 5}, ttl=900)
    daily = d["daily"]
    days = [{"date": daily["time"][i], "text": WMO.get(daily["weather_code"][i], ""),
             "high": daily["temperature_2m_max"][i], "low": daily["temperature_2m_min"][i]}
            for i in range(len(daily["time"]))]
    return d["current"]["temperature_2m"], WMO.get(d["current"]["weather_code"], ""), days


def _met_norway(loc):
    d = fetch("https://api.met.no/weatherapi/locationforecast/2.0/compact",
              {"lat": round(loc["lat"], 3), "lon": round(loc["lon"], 3)}, ttl=1800)
    series = d["properties"]["timeseries"]
    text = lambda s: next((s["data"][k]["summary"]["symbol_code"].split("_")[0] for k in
                           ("next_1_hours", "next_6_hours", "next_12_hours") if k in s["data"]), "")
    days = {}
    for s in series:
        when = datetime.fromisoformat(s["time"].replace("Z", "+00:00")).astimezone()
        temp = s["data"]["instant"]["details"]["air_temperature"]
        day = days.setdefault(when.date().isoformat(), {"temps": [], "text": ""})
        day["temps"].append(temp)
        if not day["text"] or when.hour == 12:
            day["text"] = text(s).capitalize()
    out = [{"date": k, "text": v["text"], "high": max(v["temps"]), "low": min(v["temps"])} for k, v in days.items()]
    return series[0]["data"]["instant"]["details"]["air_temperature"], text(series[0]).capitalize(), out[:5]


def _wttr(loc):
    d = fetch(f"https://wttr.in/{loc['lat']},{loc['lon']}", {"format": "j1"}, ttl=1800)
    now = d["current_condition"][0]
    days = [{"date": w["date"], "text": w["hourly"][len(w["hourly"]) // 2]["weatherDesc"][0]["value"],
             "high": float(w["maxtempC"]), "low": float(w["mintempC"])} for w in d["weather"]]
    return float(now["temp_C"]), now["weatherDesc"][0]["value"], days


def weather():
    s = core.settings.get()
    loc = s["location"]
    provider = {"open-meteo": _open_meteo, "met-norway": _met_norway, "wttr": _wttr}[s["weather_provider"]]
    temp, text, days = provider(loc)
    if s["units"] == "imperial":
        conv = lambda c: c * 9 / 5 + 32
        temp = conv(temp)
        days = [{**d, "high": conv(d["high"]), "low": conv(d["low"])} for d in days]
    unit = "°F" if s["units"] == "imperial" else "°C"
    global _line
    _line = f"{round(temp)}{unit} {text}, {loc['name']}"
    return {"title": "Weather", "head": f"{round(temp)}{unit}", "sub": f"{text} · {loc['name']}",
            "items": [{"title": datetime.fromisoformat(d["date"]).strftime("%a %d %b"), "sub": d["text"],
                       "value": f"{round(d['high'])}° / {round(d['low'])}°"} for d in days]}


def weather_line():
    """The last known weather, without waiting for the network. Refreshed in the background."""
    core.spawn(weather, name="weather")
    return _line


def prayer():
    s = core.settings.get()
    d = fetch("https://api.aladhan.com/v1/timings", {"latitude": s["location"]["lat"], "longitude": s["location"]["lon"],
                                                     "method": s["prayer_method"], "date": datetime.now().strftime("%d-%m-%Y")}, ttl=6 * 3600)
    times = {n: d["data"]["timings"][n][:5] for n in PRAYERS}
    now = datetime.now().strftime("%H:%M")
    upcoming = next((n for n in PRAYERS if times[n] > now and n != "Sunrise"), "Fajr")
    h, m = map(int, times[upcoming].split(":"))
    left = (h * 60 + m - datetime.now().hour * 60 - datetime.now().minute) % 1440
    return {"title": "Prayer times", "head": f"{upcoming} {times[upcoming]}", "sub": f"in {left // 60}h {left % 60}m",
            "items": [{"title": n, "value": t, "on": n == upcoming} for n, t in times.items()]}


def _events(data):
    for e in (data or {}).get("events", []):
        comp = e["competitions"][0]
        teams = comp["competitors"]
        state = e["status"]["type"]["state"]
        score = " - ".join(str(t.get("score", "")) for t in teams) if state != "pre" else "vs"
        when = datetime.fromisoformat(e["date"].replace("Z", "+00:00")).astimezone()
        yield {"title": f"{teams[0]['team']['displayName']}  {score}  {teams[1]['team']['displayName']}",
               "sub": e["status"]["type"]["shortDetail"] if state != "pre" else when.strftime("%a %d %b, %H:%M"),
               "img": teams[0]["team"].get("logo", ""), "on": state == "in",
               "names": " ".join(t["team"]["displayName"] for t in teams).lower(), "when": e["date"]}


def football():
    s = core.settings.get()
    items = []
    for league in s["football_leagues"][:8]:
        if not all(c.isalnum() or c in "._" for c in league):
            continue
        items += _events(fetch(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard", ttl=120))
    favourites = [t.strip().lower() for t in s["football_teams"].split(",") if t.strip()]
    if favourites:
        items = [i for i in items if any(f in i["names"] for f in favourites)]
    items.sort(key=lambda i: (not i["on"], i["when"]))
    live = sum(i["on"] for i in items)
    return {"title": "Football", "head": f"{live} live" if live else (items[0]["title"] if items else "No matches"),
            "sub": items[0]["sub"] if items else "Check leagues in Settings", "items": items[:20]}


def cricket():
    data = fetch("https://site.api.espn.com/apis/personalized/v2/scoreboard/header", {"sport": "cricket"}, ttl=90) or {}
    items = []
    for sport in data.get("sports", []):
        for league in sport.get("leagues", []):
            for e in league.get("events", []):
                sides = e.get("competitors", [])
                title = "  vs  ".join(f"{c.get('displayName', '')} {c.get('score', '')}".strip() for c in sides)
                items.append({"title": title or e.get("name", ""), "on": e.get("status") == "in",
                              "sub": " · ".join(filter(None, [league.get("shortName") or league.get("name"), e.get("summary")]))})
    items.sort(key=lambda i: not i["on"])
    return {"title": "Cricket", "head": items[0]["title"] if items else "No matches",
            "sub": items[0]["sub"] if items else "", "items": items[:20]}


def news():
    s = core.settings.get()
    country, lang = s["news_country"].upper()[:2], s["language"][:2]
    text = fetch("https://news.google.com/rss", {"hl": f"{lang}-{country}", "gl": country, "ceid": f"{country}:{lang}"},
                 ttl=900, as_json=False)
    items = []
    for node in ET.fromstring(text).iter("item"):
        headline = node.findtext("title", "")
        title, _, source = headline.rpartition(" - ")
        items.append({"title": title or headline, "sub": source})
    return {"title": "News", "head": items[0]["title"] if items else "", "sub": items[0]["sub"] if items else "",
            "items": items[:15]}


def _titles(label, items):
    items = [{"title": m["title"], "sub": " · ".join(filter(None, [m["type"], m["year"]])), "img": m["poster"],
              "value": f"{m['rating']}/10" if m["rating"] else "", "search": m["title"]} for m in items[:20]]
    return {"title": label, "head": items[0]["title"] if items else "", "sub": items[0]["sub"] if items else "",
            "img": items[0]["img"] if items else "", "items": items}


def popular():
    data = (content.tmdb("/trending/all/day") or {}).get("results", [])
    items = [content._from_tmdb(m) for m in data if m.get("media_type") != "person"] or content.cinemeta("series")
    return _titles("Most watched", items)


def top():
    data = (content.tmdb("/movie/top_rated") or {}).get("results", [])
    items = [content._from_tmdb(m, "movie") for m in data] or content.cinemeta("movie", "imdbRating") or content.cinemeta("movie")
    return _titles("Top movies & series", items)


ALL = {"weather": weather, "prayer": prayer, "football": football, "popular": popular,
       "cricket": cricket, "news": news, "top": top}


def get(widget_id):
    try:
        return {"id": widget_id, **ALL[widget_id]()}
    except Exception as e:
        core.log.warning("widget %s: %s", widget_id, type(e).__name__)
        return {"id": widget_id, "title": widget_id.capitalize(), "head": "—", "sub": "Unavailable", "items": [],
                "error": True, "time": int(time.time())}
