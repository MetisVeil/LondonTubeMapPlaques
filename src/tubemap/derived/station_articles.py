"""Find each station's own Wikipedia article, and keep its opening and its photo.

The work is almost all in the title. Wikipedia files London's stations under
three conventions - "Oval tube station", "Stratford station", "Abbey Road DLR
station" - and a wrong guess is quiet: "Aldgate station" is in Somerset.

  * Tube stations are looked up in `List of London Underground stations`, which
    names the article for every one of them.
  * Everything else is tried against the conventions in turn, and the first that
    exists and reads as a station wins.
"""

import collections
import re
import sqlite3

from ..sources import wikipedia

TABLE = "station_articles"

# A couple of stations carry a destination in their name - "Custom House for
# ExCel" - which Wikipedia does not always repeat in the article title.
FOR = re.compile(r"\s+for\s+.*$")

# In the order worth trying. "railway station" comes before "station" because the
# shorter name is often a disambiguation page, and a DLR station asks to be one
# outright because its plain name can belong to a station elsewhere.
SUFFIXES = [" railway station", " station", " tube station", " DLR station"]
DLR_SUFFIXES = [" DLR station", " station", " railway station"]

# Tried last, for a name shared with other cities: there is a Sydenham in Belfast.
IN_LONDON = [" railway station (London)", " station (London)"]


def stations(conn: sqlite3.Connection) -> dict[str, dict]:
    """Every station, with the lines through it and the modes they run on."""
    found = {uid: {"name": name, "lines": set(), "modes": set()}
             for uid, name in conn.execute(
                 "SELECT uid, name FROM tfl_network_stations")}

    for uid, line, mode in conn.execute("""
            SELECT DISTINCT s.station_uid, l.name, l.mode
            FROM tfl_network_stops s JOIN current_lines l ON l.line_id = s.line_id"""):
        if uid in found:
            found[uid]["lines"].add(line)
            found[uid]["modes"].add(mode)

    return found


def candidates(station: dict, listed: dict[str, list[str]]) -> list[str]:
    """The article names to try for a station, best guess first.

    The list is only for stations the Underground calls at: Bethnal Green is both
    a tube station and a separate Overground one, with an article each. Where it
    names several articles, as for the two Edgware Roads, the one naming the most
    of this station's lines goes first.
    """
    if "tube" in station["modes"] and (named := listed.get(station["name"])):
        lines = {line.lower() for line in station["lines"]}
        return sorted(named, key=lambda title: -sum(
            line in title.lower() for line in lines))

    plain = FOR.sub("", station["name"]).strip()
    order = DLR_SUFFIXES if station["modes"] == {"dlr"} else SUFFIXES
    return [plain + suffix for suffix in order + IN_LONDON]


def choose(tried: list[str], articles: dict[str, dict]) -> dict | None:
    """The first candidate with an article behind it that is about a station.

    The title test is there because a guess can redirect somewhere that is not a
    station, such as Cyprus the country rather than Cyprus on the DLR.
    """
    for title in tried:
        article = articles.get(title)
        if article and "station" in article["title"].lower() \
                and not article["disambiguation"]:
            return article
    return None


def store(conn: sqlite3.Connection, rows: list[tuple], table: str = TABLE) -> None:
    """Replace the table with `rows`."""
    conn.executescript(f'''
        DROP TABLE IF EXISTS "{table}";
        CREATE TABLE "{table}" (
            station_uid TEXT PRIMARY KEY,   -- tfl_network_stations.uid
            title       TEXT NOT NULL,      -- the article it resolved to
            url         TEXT NOT NULL,
            image       TEXT,               -- the lead photograph, if it has one
            summary     TEXT                -- the article's opening paragraph
        );
    ''')
    conn.executemany(f'INSERT OR REPLACE INTO "{table}" VALUES (?, ?, ?, ?, ?)', rows)
    conn.commit()


def build(conn: sqlite3.Connection) -> dict:
    """Resolve every station to an article and store what came back.

    Like `subject_facts`, the table is only replaced once the lookup has
    succeeded, which includes the list of names the tube stations depend on.
    """
    known = stations(conn)
    listed = wikipedia.station_titles()
    if not listed:
        return {"stations": len(known),
                "kept": f"existing articles - {wikipedia.STATION_LIST!r} did not come back"}

    tried = {uid: candidates(station, listed) for uid, station in known.items()}

    articles = wikipedia.fetch_articles(
        sorted({title for names in tried.values() for title in names}))

    rows, missing = [], []
    for uid, station in known.items():
        article = choose(tried[uid], articles)
        if not article:
            missing.append(station["name"])
            continue
        rows.append((uid, article["title"], article["url"], article["image"],
                     article["extract"][0] if article["extract"] else None))

    if not rows:
        return {"stations": len(known), "kept": "existing articles - nothing came back"}

    store(conn, rows)
    shared = collections.Counter(row[1] for row in rows)

    return {
        "stations": f"{len(rows)} of {len(known)} matched to an article",
        "from the list": f"{sum(1 for s in known.values() if s['name'] in listed)} named "
                         f"by {wikipedia.STATION_LIST!r}",
        "photographs": sum(1 for row in rows if row[3]),
        "summaries": sum(1 for row in rows if row[4]),
        "no article": ", ".join(sorted(missing)) or "none",
        "shared": ", ".join(f"{title} x{n}" for title, n in shared.items() if n > 1) or "none",
    }
