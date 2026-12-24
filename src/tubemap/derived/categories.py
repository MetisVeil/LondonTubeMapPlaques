"""Turn config/role_categories.md into the themed maps the page offers.

Adding a theme means editing the markdown, not this. Its shape is three levels:

    ## Arts & Literature          a group, which becomes a map of its own
    - Music                       a category within it
      - composer                  a role, matched against the plaque's own
      - subject_type: woman       or a column and value, for anything not a role
      - occupation: musician      or what Wikidata says the subject did
      - wikipedia: jazz musicians or a Wikipedia category the subject is in
      - when: 31 August - Carnival    and the day, or month, it is the map for
      - about: Notting Hill Carnival  the article explaining that occasion
      - except: film scores       less anything a loose match wrongly reached

`build(conn)` works out which plaque belongs at which station for each of them.
`in_season` picks the one the page opens with.
"""

import collections
import datetime
import json
import re
import sqlite3
import unicodedata
from pathlib import Path

import requests

from . import person_articles
from ..sources import wikipedia

GROUP = re.compile(r"^##\s+(?:\d+\.\s*)?(.+?)\s*$")
CATEGORY = re.compile(r"^-\s+(.+?)\s*$")
ENTRY = re.compile(r"^\s+-\s+(.+?)\s*$")
FILTER = re.compile(r"^(\w+):\s*(.+)$")
DASH = re.compile(r"\s[-–—]\s")
ORDINAL = re.compile(r"^\d+(?:st|nd|rd|th)\s+")

# What a "field: value" entry can match on, as the SQL test it becomes. Listed so
# that a typo is refused. `organisations` holds a JSON array, hence the LIKE.
FIELDS = {"subject_type": '"lead_subject_type" = ?',
          "gender": '"lead_subject_sex" = ?',
          "colour": '"colour" = ?',
          "area": '"area" = ?',
          "series": '"series" = ?',
          "organisation": '"organisations" LIKE \'%\' || ? || \'%\''}

# Entries answered by `derived.subject_facts` rather than by the plaque itself. A
# Wikipedia category is matched loosely, so "LGBTQ" finds "British LGBTQ writers".
FACTS = {"occupation": "value = ?", "wikipedia": "value LIKE '%' || ? || '%'"}

MONTHS = ["january", "february", "march", "april", "may", "june", "july",
          "august", "september", "october", "november", "december"]


def normalise(role: str) -> str:
    """Fold a role to match on, whichever of the dump and the file it came from.

    The dump uses curly apostrophes, and numbers the holders of a title: "58th Prime
    Minister" one month was plain "Prime Minister" the month before.
    """
    folded = unicodedata.normalize("NFKC", role).replace("’", "'").strip().lower()
    return ORDINAL.sub("", folded)


def parse(path) -> list[dict]:
    """Read the markdown into a list of categories, each with its group and rules."""
    categories, group, current = [], None, None

    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if found := GROUP.match(line):
            group = found.group(1)
        elif found := ENTRY.match(line) if line.startswith((" ", "\t")) else None:
            if current is None:
                continue
            entry = found.group(1)
            if rule := FILTER.match(entry):
                field, value = rule.group(1), rule.group(2)
                if field == "when":
                    current["when"] = when(value)
                elif field == "about":
                    current["about"] = value
                elif field == "except":
                    current["except"].append(value)
                elif field in FACTS:
                    current["facts"].append((field, value))
                elif field in FIELDS:
                    current["filters"].append((FIELDS[field], value))
                else:
                    raise ValueError(f"{entry!r}: unknown field {field!r}, expected one of "
                                     f"{sorted([*FIELDS, *FACTS, 'when', 'about', 'except'])}")
            else:
                current["roles"].append(normalise(entry))
        elif found := CATEGORY.match(line):
            current = {"name": found.group(1), "group": group, "when": None, "about": None,
                       "roles": [], "filters": [], "facts": [], "except": []}
            categories.append(current)

    return [c for c in categories if c["roles"] or c["filters"] or c["facts"]]


def when(text: str) -> dict:
    """"8 March - International Women's Day" -> the date, and what falls on it.

    A month on its own is an occasion that runs all month. The note is what the
    page says when it opens the map.
    """
    date, *note = DASH.split(text, maxsplit=1)
    day, _, month = date.strip().rpartition(" ")
    month, day = MONTHS.index(month.lower()) + 1, int(day) if day else None
    datetime.date(2027, month, 1 if day is None else day)      # refuses a day that not every year has

    return {"month": month, "day": day, "note": note[0].strip() if note else ""}


# How far ahead a build looks for an occasion, which gives each one the week up
# to and including its day. It must never be shorter than the gap between builds,
# set in .github/workflows/deploy.yml, or an occasion could be missed.
LOOKAHEAD = datetime.timedelta(days=7)

# How many stations a theme has to fill to be worth a turn on its own. Fewer make
# a map that looks broken. An occasion is shown whatever its size.
ENOUGH = 40


def upcoming(themes: list[dict], today: datetime.date) -> list[tuple]:
    """Every theme with an occasion, in the order those occasions next come round.

    Anything already past is next year's, so that a date in early January is
    still found from the end of December.
    """
    dates = []
    for theme in themes:
        occasion = theme["when"]
        if not occasion:
            continue
        date = datetime.date(today.year, occasion["month"], occasion["day"] or 1)
        if date < today:
            date = date.replace(year=today.year + 1)
        dates.append((date, theme))
    return sorted(dates, key=lambda pair: pair[0])


def occasion_text(occasion: dict) -> str:
    """"11 November - Remembrance Day", or "February - Black History Month"."""
    month = MONTHS[occasion["month"] - 1].title()
    date = f'{occasion["day"]} {month}' if occasion["day"] else month
    return f'{date} - {occasion["note"]}' if occasion["note"] else date


def why(theme: dict, themes: list[dict], today: datetime.date) -> str:
    """The line the page shows under the theme's name: why this map, today.

    A theme taking its turn has no date of its own, so it names the next one.
    """
    if theme["when"]:
        return occasion_text(theme["when"])

    ahead = upcoming(themes, today)
    if not ahead:
        return "This week's map"
    return f"This week's map - next on the calendar is {occasion_text(ahead[0][1]['when'])}"


def in_season(themes: list[dict], today: datetime.date) -> dict | None:
    """The theme to open the map with: an occasion if one is near, else a turn.

    A month-long occasion takes the whole of its month, ahead of any date inside
    it, and a dated one the week up to its day. Otherwise the week number picks,
    so every build in a week agrees without anything being remembered.
    """
    for theme in themes:
        occasion = theme["when"]
        if occasion and not occasion["day"] and occasion["month"] == today.month:
            return theme

    dated = [pair for pair in upcoming(themes, today) if pair[1]["when"]["day"]]
    if dated and dated[0][0] - today < LOOKAHEAD:
        return dated[0][1]

    spare = [t for t in themes if not t["when"] and t["group"] != "Special"
             and len(t.get("stations", ())) >= ENOUGH]
    return spare[today.isocalendar()[1] % len(spare)] if spare else None


def whole_groups(categories: list[dict]) -> list[dict]:
    """A category per group, covering every plaque that anything under it covers.

    The plaques are merged rather than the rules, or one category's exceptions would
    also remove people whom another category in the group rightly has.
    """
    merged = collections.OrderedDict()
    for category in categories:
        if category["group"] is None or category["group"] == "Special":
            continue
        whole = merged.setdefault(category["group"],
                                  {"name": category["group"], "group": None,
                                   "when": None, "about": None, "plaques": set()})
        whole["plaques"] |= category["plaques"]
    return list(merged.values())


def plaques_for(conn: sqlite3.Connection, category: dict) -> set[str]:
    """The ids of the plaques a category covers: people who match any rule, less its exceptions."""
    where, params = [], []
    if category["roles"]:
        conn.create_function("normalise", 1, normalise, deterministic=True)
        where.append("normalise(COALESCE(lead_subject_primary_role, '')) IN (%s)"
                     % ",".join("?" * len(category["roles"])))
        params += category["roles"]
    for test, value in category["filters"]:
        where.append(test)
        params.append(value)
    for kind, value in category["facts"]:
        where.append("lead_subject_wikipedia IN (SELECT subject FROM subject_facts "
                     f"WHERE kind = '{kind}' AND {FACTS[kind]})")
        params.append(value)

    clause = " OR ".join(where)
    for value in category["except"]:
        clause = (f"({clause}) AND (lead_subject_wikipedia IS NULL OR lead_subject_wikipedia "
                  "NOT IN (SELECT subject FROM subject_facts WHERE kind = 'wikipedia' "
                  "AND value LIKE '%' || ? || '%'))")
        params.append(value)

    return {row[0] for row in conn.execute(
        f"SELECT id FROM current_plaques WHERE ({clause}) "
        "AND lead_subject_type IN ('man', 'woman')", params)}


def assign(conn: sqlite3.Connection, plaque_ids: set[str]) -> dict[str, dict]:
    """Give each station one plaque from `plaque_ids`, and each plaque one station.

    The nearest pairings are taken first, and the rest fall back to the second or
    third station stored for them.
    """
    if not plaque_ids:
        return {}

    pairs = conn.execute(f"""
        SELECT a.station_uid, a.plaque_id, a.rank, a.distance_m,
               p.lead_subject_name, p.lead_subject_primary_role,
               p.lead_subject_wikipedia, p.lead_subject_image
        FROM plaque_stations a
        JOIN current_plaques p ON p.id = a.plaque_id
        WHERE a.plaque_id IN ({",".join("?" * len(plaque_ids))})
          AND p.lead_subject_name IS NOT NULL
        ORDER BY a.rank, a.distance_m
    """, list(plaque_ids)).fetchall()

    known = person_articles.portraits(conn)

    # Keyed by the person rather than the plaque: Dickens has twenty plaques, and
    # should still appear only once.
    chosen, used = {}, set()
    for uid, plaque, rank, metres, person, role, wiki, portrait in pairs:
        if uid in chosen or (wiki or person) in used:
            continue
        # Wikipedia's first: it is looked up every build, where the plaque's own link can
        # be to a file that has since been deleted.
        image = known.get(wiki) or portrait
        chosen[uid] = {"plaque": plaque, "person": person, "role": role,
                       "distance_m": round(metres), "wikipedia": wiki,
                       "person_image": image}
        used.add(wiki or person)

    return chosen


def explain(conn: sqlite3.Connection, titles: list[str]) -> dict[str, dict]:
    """The opening of each occasion's article, by the title the markdown gives it.

    Stored, so that an outage leaves what the last build found.
    """
    conn.execute("CREATE TABLE IF NOT EXISTS occasion_articles "
                 "(title TEXT PRIMARY KEY, about TEXT NOT NULL)")
    try:
        articles = wikipedia.fetch_articles(sorted(set(titles)), paragraphs=2)
    except requests.RequestException as error:
        print(f"  WARNING          keeping the last build's occasions - {type(error).__name__}")
    else:
        conn.execute("DELETE FROM occasion_articles")
        conn.executemany("INSERT INTO occasion_articles VALUES (?, ?)", [
            (title, json.dumps({key: article[key] for key in ("title", "extract", "url")}))
            for title, article in articles.items() if article["extract"]])
        conn.commit()

    return {title: json.loads(about) for title, about in
            conn.execute("SELECT title, about FROM occasion_articles")}


def build(conn: sqlite3.Connection, path) -> list[dict]:
    """Read the markdown and resolve every category to its station-by-station names."""
    categories = parse(path)
    for category in categories:
        category["plaques"] = plaques_for(conn, category)
    everything = whole_groups(categories) + categories
    abouts = explain(conn, [c["about"] for c in categories if c["about"]])

    built = []
    for category in everything:
        stations = assign(conn, category["plaques"])
        if stations:
            built.append({"name": category["name"], "group": category["group"],
                          "when": category["when"], "stations": stations,
                          "about": abouts.get(category["about"])})
    return built
