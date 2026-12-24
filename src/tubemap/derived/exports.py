"""Write the JSON the page reads beside the map: the themes, the people and the stations.

Each is a file of its own so that the page can draw the map first, and fetch the
rest only when somebody clicks a station or opens the menu.
"""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import categories, person_articles, station_articles
from .mapdata import ROOT, WEB_DATA, label, read, station_keys

CATEGORIES_SOURCE = ROOT / "config" / "role_categories.md"   # edited by hand
CATEGORIES_PATH = WEB_DATA / "categories.json"
STATIONS_PATH = WEB_DATA / "stations.json"
PEOPLE_PATH = WEB_DATA / "people.json"
SEASON_PATH = WEB_DATA / "season.json"


def export_categories(conn: sqlite3.Connection, path: Path = CATEGORIES_PATH,
                      source: Path = CATEGORIES_SOURCE) -> dict:
    """Write the themed maps the page's menu switches between."""
    stations, _, _ = read(conn)
    keys = station_keys(stations)

    themes = []
    for theme in categories.build(conn, source):
        named = {}
        for uid, plaque in theme["stations"].items():
            if uid in keys:
                named[keys[uid]] = dict(plaque, label=label(plaque["person"]))
        if named:
            themes.append({"name": theme["name"], "group": theme["group"],
                           "when": theme["when"], "about": theme["about"],
                           "stations": named})

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(themes, indent=1))

    # Reported because an occasion without its article is easy to miss on the page.
    unexplained = [t["name"] for t in themes if t["when"] and not t["about"]]
    widest = max(themes, key=lambda t: len(t["stations"]))

    return {"categories": len(themes),
            "people": export_people(conn, themes),
            "widest": f'{widest["name"]} ({len(widest["stations"])} stations)',
            "calendar": f'{sum(1 for t in themes if t["when"])} occasions'
                        + (f", no article for {', '.join(unexplained)}" if unexplained else ""),
            "in season": export_season(themes),
            "path": str(path)}


def export_stations(conn: sqlite3.Connection, path: Path = STATIONS_PATH) -> dict:
    """Write what Wikipedia says about each station, keyed as map.json keys them."""
    stations, _, _ = read(conn)
    keys = station_keys(stations)

    written = {keys[uid]: {"title": title, "url": url, "image": image, "summary": summary}
               for uid, title, url, image, summary in conn.execute(
                   f'SELECT station_uid, title, url, image, summary FROM "{station_articles.TABLE}"')
               if uid in keys}

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(written, indent=1))

    return {"stations": f"{len(written)} of {len(stations)} with an article",
            "photographs": sum(1 for s in written.values() if s["image"]),
            "path": str(path)}


def export_people(conn: sqlite3.Connection, themes: list[dict],
                  path: Path = PEOPLE_PATH) -> str:
    """Write the opening paragraph about each person a themed map names, by Wikipedia URL."""
    summaries = dict(conn.execute(
        f'SELECT subject, summary FROM "{person_articles.TABLE}" WHERE summary IS NOT NULL'))

    named = {person["wikipedia"] for theme in themes for person in theme["stations"].values()
             if person.get("wikipedia")}
    # Sorted, because the file is committed and a set changes order every run.
    written = {url: summaries[url] for url in sorted(named) if url in summaries}

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(written, indent=1))

    return f"{len(written)} of {len(named)} with a paragraph -> {path}"


def export_season(themes: list[dict], path: Path = SEASON_PATH, today=None) -> str:
    """Write the one theme to open the map with, and the reason the page gives for it."""
    today = today or datetime.now(timezone.utc).date()
    chosen = categories.in_season(themes, today)

    if chosen:
        chosen = dict(chosen, note=categories.why(chosen, themes, today))

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(chosen, indent=1))

    if not chosen:
        return "nothing"
    return f'{chosen["name"]} ({len(chosen["stations"])} stations) - {chosen["note"]}'
