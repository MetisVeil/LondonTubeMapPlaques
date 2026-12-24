"""Keep the opening of each plaque subject's Wikipedia article, and their portrait.

The station panel says what a station is; this is the same thing for the person
a themed map puts on one, so that clicking either gives the same kind of answer.

Simpler than `station_articles`, because there is nothing to guess: a plaque
already carries the subject's Wikipedia URL, and the title is the last segment of
it. What the lookup is for is the content - the opening paragraph, and the lead
image, which is also the portrait `derived.categories` puts on the map.

Fetching the portrait here rather than page by page is most of the point. The
categories used to scrape one Wikipedia page per person, which is over a
thousand requests a build; this asks for twenty at a time.
"""

import sqlite3
from urllib.parse import unquote

from ..sources import wikipedia

TABLE = "person_articles"

# Portraits picked by hand, by article title, for the few pages that show one
# Wikipedia's API does not count as the page's image. Used only if it has none.
PICKED = {
    "Harry Mallin": "https://upload.wikimedia.org/wikipedia/commons/7/71/HarryMallin.jpg",
    "Leslie Hutchinson": "https://upload.wikimedia.org/wikipedia/en/f/f9/Hutch_1930s.jpg",
    "My Beautiful Laundrette":
        "https://upload.wikimedia.org/wikipedia/en/8/8b/My_Beautiful_Laundrette_Poster.jpg",
}


def subjects(conn: sqlite3.Connection) -> dict[str, str]:
    """The Wikipedia page title behind every plaque that names one, by URL."""
    return {url: unquote(url.rsplit("/", 1)[-1]).replace("_", " ")
            for (url,) in conn.execute(
                "SELECT DISTINCT lead_subject_wikipedia FROM current_plaques "
                "WHERE lead_subject_wikipedia IS NOT NULL")}


def store(conn: sqlite3.Connection, rows: list[tuple], table: str = TABLE) -> None:
    """Replace the table with `rows`."""
    conn.executescript(f'''
        DROP TABLE IF EXISTS "{table}";
        CREATE TABLE "{table}" (
            subject TEXT PRIMARY KEY,   -- plaques.lead_subject_wikipedia, as stored
            title   TEXT NOT NULL,      -- the article it resolved to
            url     TEXT NOT NULL,
            image   TEXT,               -- the lead portrait, if it has one
            summary TEXT                -- the article's opening paragraph
        );
    ''')
    conn.executemany(f'INSERT OR REPLACE INTO "{table}" VALUES (?, ?, ?, ?, ?)', rows)
    conn.commit()


def portraits(conn: sqlite3.Connection, table: str = TABLE) -> dict[str, str]:
    """The portrait for each subject that has one, by the URL the plaque carries.

    Read back by `derived.categories`, which runs after this.
    """
    try:
        return {url: image for url, image in conn.execute(
            f'SELECT subject, image FROM "{table}" WHERE image IS NOT NULL')}
    except sqlite3.OperationalError:      # no build has written it yet
        return {}


def build(conn: sqlite3.Connection) -> dict:
    """Look up every subject and store what came back.

    Like `subject_facts`, the table is only replaced once the lookup has
    succeeded: a rebuild that runs while Wikipedia is unreachable should leave
    the last build's articles in place rather than emptying every panel.
    """
    pages = subjects(conn)
    articles = wikipedia.fetch_articles(sorted(set(pages.values())))

    # Free portraits first. A few hundred subjects have only a non-free one, so
    # those are asked for again, taking whatever their page shows.
    bare = [title for title, article in articles.items() if not article["image"]]
    for title, article in wikipedia.fetch_articles(bare, licence="any").items():
        articles[title]["image"] = article["image"]

    rows = []
    for url, title in pages.items():
        article = articles.get(title)
        if not article or article["disambiguation"]:
            continue
        rows.append((url, article["title"], article["url"],
                     article["image"] or PICKED.get(title),
                     article["extract"][0] if article["extract"] else None))

    if not rows:
        return {"subjects": len(pages), "kept": "existing articles - nothing came back"}

    store(conn, rows)
    return {
        "subjects": f"{len(rows)} of {len(pages)} matched to an article",
        "portraits": sum(1 for row in rows if row[3]),
        "summaries": sum(1 for row in rows if row[4]),
    }


if __name__ == "__main__":
    import sqlite3 as _sqlite3

    conn = _sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE current_plaques (lead_subject_wikipedia TEXT);
        INSERT INTO current_plaques VALUES
            ('https://en.wikipedia.org/wiki/Ada_Lovelace'),
            ('https://en.wikipedia.org/wiki/Ada_Lovelace'),
            ('https://en.wikipedia.org/wiki/Jimi_Hendrix'),
            (NULL);
    """)
    assert subjects(conn) == {
        "https://en.wikipedia.org/wiki/Ada_Lovelace": "Ada Lovelace",
        "https://en.wikipedia.org/wiki/Jimi_Hendrix": "Jimi Hendrix"}

    # A percent-encoded title, which is how an apostrophe reaches the dump.
    conn.execute("INSERT INTO current_plaques VALUES "
                 "('https://en.wikipedia.org/wiki/Bridget_O%27Connor')")
    assert subjects(conn)["https://en.wikipedia.org/wiki/Bridget_O%27Connor"] \
        == "Bridget O'Connor"

    assert portraits(conn) == {}         # no table yet
    store(conn, [("u", "Ada Lovelace", "url", "portrait.jpg", "Ada was."),
                 ("v", "Nobody", "url", None, "Nobody was.")])
    assert portraits(conn) == {"u": "portrait.jpg"}
    print("ok")
