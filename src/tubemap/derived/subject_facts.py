"""Look up what Wikipedia and Wikidata already know about each plaque's subject.

Open Plaques' roles are free text, with over a thousand spellings of a job, so a
theme written against them needs extending by hand. These two do not:

  * Wikidata's occupations have a subclass tree, so asking for `writer` also
    answers for poets, novelists and playwrights.
  * Wikipedia's categories cover what Wikidata leaves sparse, like who was a
    refugee or part of a movement.

`build(conn)` stores both as (subject, kind, value) rows, keyed by the Wikipedia
URL the plaque carries, for `derived.categories` to match against.
"""

import sqlite3
import time

from ..sources import wikipedia
from .person_articles import subjects

TABLE = "subject_facts"

WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"

# Nobody is waiting for a build, so it can afford to be slow between requests.
PAUSE_S = 0.5

# Titles per Wikipedia request, which is the documented ceiling, and items per
# Wikidata query, which has to finish well inside 60 seconds: past that Wikidata
# sends half an answer with a 200 on it. Fifty take about ten.
TITLE_BATCH = 50
ITEM_BATCH = 50

# The occupations a category may ask for, and the word the markdown uses for
# each. Every one is the top of a subclass tree rather than a leaf.
#
# `scientist` is the loose one - Wikidata's tree under it reaches historians and
# economists - so prefer a narrower word where one fits.
OCCUPATIONS = {
    "Q36180": "writer", "Q1930187": "journalist", "Q42973": "architect",
    "Q1028181": "painter", "Q1281618": "sculptor", "Q639669": "musician",
    "Q177220": "singer", "Q36834": "composer", "Q33999": "actor",
    "Q245068": "comedian", "Q5716684": "dancer", "Q2066131": "athlete",
    "Q81096": "engineer", "Q205375": "inventor", "Q901": "scientist",
    "Q39631": "physician", "Q47064": "military personnel",
    "Q15253558": "activist", "Q82955": "politician", "Q11900058": "explorer",
}


def from_wikipedia(titles: list[str]) -> tuple[dict, dict]:
    """Fetch each title's Wikidata id and its categories.

    A plaque can carry an old name for a page, so each title is followed through
    `redirects` to the current one, which the categories arrive under.
    """
    items, categories, canonical = {}, {}, {}

    for start in range(0, len(titles), TITLE_BATCH):
        batch = titles[start:start + TITLE_BATCH]
        params = {"action": "query", "format": "json", "redirects": "1",
                  "prop": "pageprops|categories", "ppprop": "wikibase_item",
                  "cllimit": "max", "clshow": "!hidden", "titles": "|".join(batch)}
        renamed = {}

        while True:
            body = wikipedia.reply(
                wikipedia.session.get(wikipedia.API, params=params, timeout=60))
            query = body.get("query", {})

            for hop in query.get("normalized", []) + query.get("redirects", []):
                renamed[hop["from"]] = hop["to"]

            for page in query.get("pages", {}).values():
                title = page["title"]
                if item := page.get("pageprops", {}).get("wikibase_item"):
                    items[title] = item
                categories.setdefault(title, []).extend(
                    c["title"].removeprefix("Category:") for c in page.get("categories", []))

            if "continue" not in body:
                break
            params.update(body["continue"])

        for title in batch:
            canonical[title] = wikipedia.follow(title, renamed)
        time.sleep(PAUSE_S)

    return {t: items.get(c) for t, c in canonical.items()}, \
           {t: categories.get(c, []) for t, c in canonical.items()}


def from_wikidata(item_ids: list[str]) -> dict[str, set[str]]:
    """Which of `OCCUPATIONS` each item has, following the subclass tree up.

    P106 is the occupation, and P279* is "or anything that is a kind of it".
    """
    targets = " ".join("wd:" + q for q in OCCUPATIONS)
    found: dict[str, set[str]] = {}

    for start in range(0, len(item_ids), ITEM_BATCH):
        values = " ".join("wd:" + q for q in item_ids[start:start + ITEM_BATCH])
        query = ("SELECT DISTINCT ?item ?occupation WHERE { "
                 f"VALUES ?item {{ {values} }} VALUES ?occupation {{ {targets} }} "
                 "?item wdt:P106/wdt:P279* ?occupation }")

        reply = wikipedia.session.post(
            WIKIDATA_SPARQL, data={"query": query, "format": "json"},
            headers={"Accept": "application/sparql-results+json"}, timeout=180)
        reply.raise_for_status()

        for row in reply.json()["results"]["bindings"]:
            item = row["item"]["value"].rsplit("/", 1)[-1]
            occupation = row["occupation"]["value"].rsplit("/", 1)[-1]
            found.setdefault(item, set()).add(OCCUPATIONS[occupation])
        time.sleep(PAUSE_S)

    return found


def store(conn: sqlite3.Connection, facts: list[tuple[str, str, str]], table: str = TABLE) -> None:
    """Replace the table with `facts`."""
    conn.executescript(f'''
        DROP TABLE IF EXISTS "{table}";
        CREATE TABLE "{table}" (
            subject TEXT NOT NULL,   -- the plaque's lead_subject_wikipedia URL
            kind    TEXT NOT NULL,   -- 'occupation' or 'wikipedia'
            value   TEXT NOT NULL,
            PRIMARY KEY (subject, kind, value)
        );
    ''')
    conn.executemany(f'INSERT OR IGNORE INTO "{table}" VALUES (?, ?, ?)', facts)
    conn.execute(f'CREATE INDEX "{table}_lookup" ON "{table}" (kind, value)')
    conn.commit()


def build(conn: sqlite3.Connection) -> dict:
    """Look up every subject and store what came back.

    The table is only replaced once the whole lookup has succeeded, so an outage
    leaves the last build's facts in place.
    """
    pages = subjects(conn)

    items, categories = from_wikipedia(sorted(set(pages.values())))
    occupations = from_wikidata(sorted({i for i in items.values() if i}))

    facts = []
    for url, title in pages.items():
        for occupation in occupations.get(items.get(title), ()):
            facts.append((url, "occupation", occupation))
        for category in categories.get(title, ()):
            facts.append((url, "wikipedia", category))

    if not facts:
        return {"looked up": 0, "kept": "existing facts - nothing came back"}

    store(conn, facts)
    return {
        "subjects": f"{len(pages)} with a Wikipedia page",
        "identified": f"{sum(1 for i in items.values() if i)} found on Wikidata",
        "occupations": sum(len(v) for v in occupations.values()),
        "categories": sum(len(v) for v in categories.values()),
    }
